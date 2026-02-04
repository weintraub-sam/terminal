from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from terminal.patches import apply_ops, load_yaml
from terminal.schema import Book, ScalarRange, Scenario


@dataclass
class CompileResult:
    instance: Dict[str, Any]
    book: Book


def load_book(path: str) -> Dict[str, Any]:
    return load_yaml(path)


def load_scenario(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    return load_yaml(path)


def _select_resource_value(range_value: ScalarRange, risk_mode: str) -> float:
    if risk_mode == "optimistic":
        return range_value.high
    if risk_mode == "conservative":
        return range_value.low
    return range_value.base


def _select_demand_value(range_value: ScalarRange, risk_mode: str) -> float:
    if risk_mode == "optimistic":
        return range_value.low
    if risk_mode == "conservative":
        return range_value.high
    return range_value.base


def _select_revenue_value(range_value: ScalarRange, risk_mode: str) -> float:
    if risk_mode == "optimistic":
        return range_value.high
    if risk_mode == "conservative":
        return range_value.low
    return range_value.base


def _series_to_list(
    series: Dict[str, ScalarRange],
    quarters: List[str],
    selector: Callable[[ScalarRange], float],
) -> List[float]:
    return [selector(series[q]) for q in quarters]


def _normalize_delta_series(values: List[float], horizon: int) -> List[float]:
    if len(values) >= horizon:
        return values[:horizon]
    return values + [0.0] * (horizon - len(values))


def _objective_definition(objective: str) -> str:
    if objective == "max_ship":
        return "maximize sum(ship[c,t] * priority_weight[c])"
    if objective == "min_cum_backlog":
        return "minimize sum(backlog[t])"
    if objective == "max_revenue":
        return "maximize sum(ship[c,t] * unit_revenue[c,t])"
    raise ValueError(f"Unsupported objective: {objective}")


def compile_book(
    book_path: str,
    scenario_path: Optional[str],
) -> CompileResult:
    raw_book = load_book(book_path)
    scenario_payload = load_scenario(scenario_path)
    scenario_id = None
    risk_mode = "base"
    objective = "max_ship"
    if scenario_payload:
        scenario = Scenario(**scenario_payload)
        raw_book = apply_ops(raw_book, scenario.ops)
        scenario_id = scenario.scenario_id
        if scenario.risk_mode:
            risk_mode = scenario.risk_mode
        if scenario.objective:
            objective = scenario.objective

    book = Book.model_validate(raw_book)

    risk_mode = risk_mode.lower().strip()
    objective = objective.lower().strip()
    horizon = len(book.quarters)

    resource_selector = partial(_select_resource_value, risk_mode=risk_mode)
    demand_selector = partial(_select_demand_value, risk_mode=risk_mode)
    revenue_selector = partial(_select_revenue_value, risk_mode=risk_mode)

    resource_ids = sorted(book.resources.keys())
    resources: Dict[str, Dict[str, Any]] = {}
    for resource_id in resource_ids:
        resource = book.resources[resource_id]
        availability = _series_to_list(
            resource.availability,
            book.quarters,
            resource_selector,
        )
        sources: Dict[str, Dict[str, Any]] = {}
        if resource.sources:
            for source_id, source in resource.sources.items():
                source_availability = _series_to_list(
                    source.availability,
                    book.quarters,
                    resource_selector,
                )
                unit_price = None
                if source.unit_price:
                    unit_price = _series_to_list(
                        source.unit_price,
                        book.quarters,
                        revenue_selector,
                    )
                sources[source_id] = {
                    "name": source.name,
                    "units": source.units,
                    "availability": source_availability,
                    "unit_price": unit_price,
                }
        resources[resource_id] = {
            "kind": resource.kind,
            "name": resource.name,
            "units": resource.units,
            "availability": availability,
            "sources": sources,
        }

    contract_ids = sorted(book.demand.keys())
    demand: Dict[str, Dict[str, Any]] = {}
    for contract_id in contract_ids:
        contract = book.demand[contract_id]
        demand_units = _series_to_list(
            contract.units,
            book.quarters,
            demand_selector,
        )
        if contract.unit_revenue:
            unit_revenue = _series_to_list(
                contract.unit_revenue,
                book.quarters,
                revenue_selector,
            )
        else:
            unit_revenue = [1.0 for _ in range(horizon)]
        demand[contract_id] = {
            "contract_class": contract.contract_class,
            "enabled": contract.enabled,
            "priority_weight": contract.priority_weight,
            "resource_multipliers": contract.resource_multipliers,
            "units": demand_units,
            "unit_revenue": unit_revenue,
        }

    option_ids = sorted(book.options.keys())
    options: Dict[str, Dict[str, Any]] = {}
    for option_id in option_ids:
        option = book.options[option_id]
        deltas: Dict[str, List[float]] = {}
        for resource_id, series in option.deltas.items():
            deltas[resource_id] = _normalize_delta_series(series, horizon)
        exclusive_window = None
        if option.exclusive_window is not None:
            exclusive_window = {
                "start": option.exclusive_window.start,
                "end": option.exclusive_window.end,
            }
        options[option_id] = {
            "description": option.description,
            "type": option.type,
            "earliest_start": option.earliest_start,
            "latest_start": option.latest_start,
            "exclusive_group": option.exclusive_group,
            "exclusive_window": exclusive_window,
            "requires": list(option.requires or []),
            "deltas": deltas,
        }

    assumptions = [
        "Risk mapping: demand uses low/base/high for optimistic/base/conservative; "
        "resources use high/base/low for optimistic/base/conservative.",
        "Option deltas are per-quarter series relative to the option start (additive expansion).",
        "Budget resources enforce nonnegative availability with slack for diagnosis.",
        "Production equals shipments (no inventory modeled).",
        "Exclusive groups enforce at most one option start; windows constrain exclusivity when provided.",
        "Option requires enforce prerequisite selection (required option must start no later than dependent).",
        "Total demand is the sum of enabled contracts.",
        "Unit revenue defaults to 1.0 if omitted; used only for max_revenue objective.",
        "Source-level availability/prices are informational; solver uses aggregated availability.",
    ]
    if scenario_id:
        assumptions.append(
            "Scenario timing is encoded in patch files; week/month mapping is approximated to quarters."
        )

    instance = {
        "scenario_id": scenario_id or "base",
        "risk_mode": risk_mode,
        "objective": objective,
        "quarters": book.quarters,
        "resources": resources,
        "bom": book.bom.components,
        "demand": demand,
        "options": options,
        "resource_ids": resource_ids,
        "contract_ids": contract_ids,
        "option_ids": option_ids,
        "manifest": {
            "book_path": book_path,
            "scenario_path": scenario_path,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "objective": objective,
            "objective_definition": _objective_definition(objective),
            "assumptions": assumptions,
        },
    }

    return CompileResult(instance=instance, book=book)


def write_instance(instance: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(instance, handle, indent=2, sort_keys=True)
