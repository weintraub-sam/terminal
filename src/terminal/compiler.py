from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from terminal.patches import apply_ops, load_yaml
from terminal.schema import Book, Scenario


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


def _series_to_list(series: Dict[str, float], quarters: List[str]) -> List[float]:
    return [float(series[q]) for q in quarters]


def _normalize_delta_series(values: List[float], horizon: int) -> List[float]:
    if len(values) >= horizon:
        return values[:horizon]
    return values + [0.0] * (horizon - len(values))


def _objective_definition(objective: str) -> str:
    if objective == "max_ship":
        return "maximize sum(ship[c,t] * priority_weight[c])"
    if objective == "min_cum_backlog":
        return "minimize sum(backlog[c,t] * priority_weight[c])"
    if objective == "max_revenue":
        return (
            "maximize sum(ship[c,t] * unit_revenue[c,t]) "
            "- sum(backlog[c,t] * late_penalty[c,t]) "
            "- sum(component_cost[r,t])"
        )
    raise ValueError(f"Unsupported objective: {objective}")


def compile_book(
    book_path: str,
    scenario_path: Optional[str],
) -> CompileResult:
    raw_book = load_book(book_path)
    scenario_payload = load_scenario(scenario_path)
    scenario_id = None
    objective_override = None
    if scenario_payload:
        scenario = Scenario(**scenario_payload)
        raw_book = apply_ops(raw_book, scenario.ops)
        scenario_id = scenario.scenario_id
        objective_override = scenario.objective

    book = Book.model_validate(raw_book)

    objective = (objective_override or book.objective or "max_ship").lower().strip()
    horizon = len(book.quarters)

    resources: Dict[str, Dict[str, Any]] = {}
    for resource_id in sorted(book.resources.keys()):
        resource = book.resources[resource_id]
        availability = _series_to_list(resource.availability, book.quarters)
        if resource.unit_cost:
            unit_cost = _series_to_list(resource.unit_cost, book.quarters)
        else:
            unit_cost = [0.0 for _ in range(horizon)]
        resources[resource_id] = {
            "kind": resource.kind,
            "availability": availability,
            "unit_cost": unit_cost,
        }

    demand: Dict[str, Dict[str, Any]] = {}
    for contract_id in sorted(book.demand.keys()):
        contract = book.demand[contract_id]
        demand_units = _series_to_list(contract.units, book.quarters)
        if contract.unit_revenue:
            unit_revenue = _series_to_list(contract.unit_revenue, book.quarters)
        else:
            unit_revenue = [1.0 for _ in range(horizon)]
        if contract.late_penalty:
            late_penalty = _series_to_list(contract.late_penalty, book.quarters)
        else:
            late_penalty = [0.0 for _ in range(horizon)]
        downpayment: Dict[str, List[float]] = {}
        if contract.downpayment:
            for resource_id, series in contract.downpayment.items():
                downpayment[resource_id] = _series_to_list(series, book.quarters)
        demand[contract_id] = {
            "selectable": contract.selectable,
            "priority_weight": contract.priority_weight,
            "resource_multipliers": contract.resource_multipliers,
            "units": demand_units,
            "unit_revenue": unit_revenue,
            "late_penalty": late_penalty,
            "downpayment": downpayment,
        }

    options: Dict[str, Dict[str, Any]] = {}
    for option_id in sorted(book.options.keys()):
        option = book.options[option_id]
        deltas: Dict[str, List[float]] = {}
        for resource_id, series in option.deltas.items():
            deltas[resource_id] = _normalize_delta_series(series, horizon)
        options[option_id] = {
            "enabled": option.enabled,
            "must_select": option.must_select,
            "option_cost": option.option_cost,
            "earliest_start": option.earliest_start,
            "latest_start": option.latest_start,
            "exclusive_group": option.exclusive_group,
            "requires": list(option.requires or []),
            "requires_selected": list(option.requires_selected or []),
            "deltas": deltas,
        }

    model_assumptions = [
        "Production equals shipments (no inventory modeled).",
        "Option deltas are per-period series relative to the option start (additive expansion).",
        "Budget resources enforce nonnegative availability per period.",
        "Stock resources enforce nonnegative cumulative balance across periods.",
        "Exclusive groups enforce at most one option start per group.",
        "Option requires enforce prerequisite selection (required option must start no later than dependent).",
        "Option requires_selected enforce co-selection at some time (no timing order).",
        "Total demand is the sum of accepted contracts.",
        "Unit revenue defaults to 1.0 if omitted; late penalty defaults to 0.0.",
        "Component unit cost defaults to 0.0 if omitted.",
        "Downpayments apply only if a contract is accepted.",
    ]

    instance = {
        "scenario_id": scenario_id or "base",
        "objective": objective,
        "quarters": book.quarters,
        "assumptions": list(book.assumptions or []),
        "model_assumptions": model_assumptions,
        "resources": resources,
        "bom": book.bom.components,
        "demand": demand,
        "options": options,
        "manifest": {
            "book_path": book_path,
            "scenario_path": scenario_path,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "objective": objective,
            "objective_definition": _objective_definition(objective),
        },
    }

    return CompileResult(instance=instance, book=book)


def write_instance(instance: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(instance, handle, indent=2, sort_keys=True)
