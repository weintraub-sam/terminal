from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from terminal.catalog import patchable_paths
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
    base_book = Book.model_validate(raw_book)
    book_payload = base_book.model_dump()
    scenario_payload = load_scenario(scenario_path)
    scenario_id = None
    objective_override = None
    if scenario_payload:
        scenario = Scenario(**scenario_payload)
        scenario_id = scenario.scenario_id
        objective_override = scenario.objective
        if scenario.ops:
            allowed = set(patchable_paths(base_book))
            for op in scenario.ops:
                if op.path not in allowed:
                    raise ValueError(f"Scenario op path not allowed: {op.path}")
            book_payload = apply_ops(book_payload, scenario.ops)

    book = Book.model_validate(book_payload)

    objective = (objective_override or book.objective or "max_ship").lower().strip()
    horizon = len(book.periods)

    resources: Dict[str, Dict[str, Any]] = {}
    for resource_id in sorted(book.resources.keys()):
        resource = book.resources[resource_id]
        availability = [float(value) for value in resource.availability]
        if resource.unit_cost:
            unit_cost = [float(value) for value in resource.unit_cost]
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
        demand_units = [float(value) for value in contract.units]
        if contract.unit_revenue:
            unit_revenue = [float(value) for value in contract.unit_revenue]
        else:
            unit_revenue = [1.0 for _ in range(horizon)]
        if contract.late_penalty:
            late_penalty = [float(value) for value in contract.late_penalty]
        else:
            late_penalty = [0.0 for _ in range(horizon)]
        demand[contract_id] = {
            "selectable": contract.selectable,
            "priority_weight": contract.priority_weight,
            "resource_multipliers": contract.resource_multipliers,
            "units": demand_units,
            "unit_revenue": unit_revenue,
            "late_penalty": late_penalty,
        }

    options: Dict[str, Dict[str, Any]] = {}
    for option_id in sorted(book.options.keys()):
        option = book.options[option_id]
        deltas: Dict[str, List[float]] = {}
        for resource_id, series in option.deltas.items():
            deltas[resource_id] = [float(value) for value in series]
        options[option_id] = {
            "enabled": option.enabled,
            "must_select": option.must_select,
            "earliest_start": option.earliest_start,
            "latest_start": option.latest_start,
            "exclusive_group": option.exclusive_group,
            "requires": list(option.requires or []),
            "deltas": deltas,
        }

    model_assumptions = [
        "Production equals shipments (no inventory modeled).",
        "Option deltas are per-period series relative to the option start (additive expansion).",
        "Budget resources enforce nonnegative availability per period.",
        "Stock resources enforce nonnegative cumulative balance across periods.",
        "Exclusive groups enforce at most one option start per group.",
        "Option requires enforce prerequisite selection (required option must start no later than dependent).",
        "Total demand is the sum of accepted contracts.",
        "Unit revenue defaults to 1.0 if omitted; late penalty defaults to 0.0.",
        "Component unit cost defaults to 0.0 if omitted.",
    ]

    instance = {
        "scenario_id": scenario_id or "base",
        "objective": objective,
        "periods": book.periods,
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
