from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional

from terminal.report import compute_resource_usage


def _periods(instance: Dict[str, Any], results: Dict[str, Any]) -> List[str]:
    return results.get("periods") or instance["periods"]


def _write_jsonl(path: str, rows: Iterable[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True))
            handle.write("\n")


def build_var_values(instance: Dict[str, Any], results: Dict[str, Any]) -> List[Dict[str, Any]]:
    periods = _periods(instance, results)
    demand = instance["demand"]
    options = instance["options"]
    ship_by_contract = results.get("ship_by_contract", {})
    backlog_by_contract = results.get("backlog_by_contract", {})
    selected_options = results.get("selected_options", {})
    accepted_contracts = results.get("accepted_contracts", {})

    rows: List[Dict[str, Any]] = []

    for contract_id in sorted(demand.keys()):
        ship_series = ship_by_contract.get(contract_id, [0.0 for _ in periods])
        backlog_series = backlog_by_contract.get(contract_id, [0.0 for _ in periods])
        for t, period in enumerate(periods):
            rows.append(
                {
                    "var": "ship",
                    "contract": contract_id,
                    "option": None,
                    "t": t,
                    "period": period,
                    "value": float(ship_series[t]) if t < len(ship_series) else 0.0,
                }
            )
            rows.append(
                {
                    "var": "backlog",
                    "contract": contract_id,
                    "option": None,
                    "t": t,
                    "period": period,
                    "value": float(backlog_series[t]) if t < len(backlog_series) else 0.0,
                }
            )

    for option_id in sorted(options.keys()):
        chosen_period = selected_options.get(option_id)
        for t, period in enumerate(periods):
            rows.append(
                {
                    "var": "start",
                    "contract": None,
                    "option": option_id,
                    "t": t,
                    "period": period,
                    "value": 1.0 if chosen_period == period else 0.0,
                }
            )

    for contract_id in sorted(demand.keys()):
        if not demand[contract_id].get("selectable", False):
            continue
        rows.append(
            {
                "var": "accept",
                "contract": contract_id,
                "option": None,
                "t": None,
                "period": None,
                "value": 1.0 if accepted_contracts.get(contract_id) else 0.0,
            }
        )

    return rows


def build_con_rows(instance: Dict[str, Any], results: Dict[str, Any]) -> List[Dict[str, Any]]:
    periods = _periods(instance, results)
    resources = instance["resources"]
    capacities = results.get("effective_capacities", {})
    usage = compute_resource_usage(instance, results)

    rows: List[Dict[str, Any]] = []
    for resource_id in sorted(resources.keys()):
        kind = resources[resource_id]["kind"]
        if kind in ("component", "constraint"):
            series = usage.get(resource_id, [0.0 for _ in periods])
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            for t, period in enumerate(periods):
                lhs = float(series[t]) if t < len(series) else 0.0
                rhs = float(cap_series[t]) if t < len(cap_series) else 0.0
                rows.append(
                    {
                        "family": "capacity",
                        "resource": resource_id,
                        "t": t,
                        "period": period,
                        "lhs": lhs,
                        "rhs": rhs,
                        "sense": "<=",
                        "slack": rhs - lhs,
                        "utilization": (lhs / rhs) if rhs else None,
                    }
                )
        elif kind == "budget":
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            for t, period in enumerate(periods):
                lhs = float(cap_series[t]) if t < len(cap_series) else 0.0
                rows.append(
                    {
                        "family": "budget_nonneg",
                        "resource": resource_id,
                        "t": t,
                        "period": period,
                        "lhs": lhs,
                        "rhs": 0.0,
                        "sense": ">=",
                        "slack": lhs,
                        "utilization": None,
                    }
                )
        elif kind == "stock":
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            cumulative = 0.0
            for t, period in enumerate(periods):
                value = float(cap_series[t]) if t < len(cap_series) else 0.0
                cumulative += value
                rows.append(
                    {
                        "family": "stock_cum_nonneg",
                        "resource": resource_id,
                        "t": t,
                        "period": period,
                        "lhs": cumulative,
                        "rhs": 0.0,
                        "sense": ">=",
                        "slack": cumulative,
                        "utilization": None,
                    }
                )
    return rows


def build_coefficients(instance: Dict[str, Any], results: Dict[str, Any]) -> List[Dict[str, Any]]:
    periods = _periods(instance, results)
    resources = instance["resources"]
    demand = instance["demand"]
    bom = instance.get("bom", {}) or {}

    component_resources = [
        rid for rid in resources.keys() if resources[rid]["kind"] == "component"
    ]
    constraint_resources = [
        rid for rid in resources.keys() if resources[rid]["kind"] == "constraint"
    ]

    rows: List[Dict[str, Any]] = []
    for resource_id in sorted(component_resources + constraint_resources):
        kind = resources[resource_id]["kind"]
        units_per_sku = float(bom.get(resource_id, 0.0)) if kind == "component" else 0.0
        if kind == "component" and units_per_sku <= 0:
            continue
        for contract_id in sorted(demand.keys()):
            multiplier = float(
                demand[contract_id].get("resource_multipliers", {}).get(resource_id, 1.0)
            )
            if kind == "component":
                coef = units_per_sku * multiplier
                source = f"bom[{resource_id}] * multiplier[{contract_id},{resource_id}]"
            else:
                coef = multiplier
                source = f"multiplier[{contract_id},{resource_id}]"
            for t, period in enumerate(periods):
                rows.append(
                    {
                        "con_family": "capacity",
                        "con_key": {"resource": resource_id, "t": t, "period": period},
                        "var": "ship",
                        "var_key": {"contract": contract_id, "t": t, "period": period},
                        "coef": coef,
                        "source": source,
                    }
                )
    return rows


def build_obj_terms(instance: Dict[str, Any], results: Dict[str, Any]) -> List[Dict[str, Any]]:
    periods = _periods(instance, results)
    demand = instance["demand"]
    resources = instance["resources"]
    bom = instance.get("bom", {}) or {}

    ship_by_contract = results.get("ship_by_contract", {})
    backlog_by_contract = results.get("backlog_by_contract", {})

    component_resources = [
        rid for rid in resources.keys() if resources[rid]["kind"] == "component"
    ]

    rows: List[Dict[str, Any]] = []
    for contract_id in sorted(demand.keys()):
        contract = demand[contract_id]
        ship_series = ship_by_contract.get(contract_id, [0.0 for _ in periods])
        backlog_series = backlog_by_contract.get(contract_id, [0.0 for _ in periods])
        revenue_series = contract.get("unit_revenue") or [1.0 for _ in periods]
        penalty_series = contract.get("late_penalty") or [0.0 for _ in periods]
        for t, period in enumerate(periods):
            ship_value = float(ship_series[t]) if t < len(ship_series) else 0.0
            backlog_value = float(backlog_series[t]) if t < len(backlog_series) else 0.0
            revenue_coef = float(revenue_series[t]) if t < len(revenue_series) else 0.0
            penalty_coef = float(penalty_series[t]) if t < len(penalty_series) else 0.0
            rows.append(
                {
                    "term": "revenue",
                    "keys": {"contract": contract_id, "t": t, "period": period},
                    "coef": revenue_coef,
                    "var": "ship",
                    "value": ship_value,
                    "contribution": revenue_coef * ship_value,
                }
            )
            rows.append(
                {
                    "term": "late_penalty",
                    "keys": {"contract": contract_id, "t": t, "period": period},
                    "coef": -penalty_coef,
                    "var": "backlog",
                    "value": backlog_value,
                    "contribution": -penalty_coef * backlog_value,
                }
            )

            for resource_id in sorted(component_resources):
                units_per_sku = float(bom.get(resource_id, 0.0))
                if units_per_sku <= 0:
                    continue
                multiplier = float(
                    contract.get("resource_multipliers", {}).get(resource_id, 1.0)
                )
                unit_cost_series = resources[resource_id].get("unit_cost") or [
                    0.0 for _ in periods
                ]
                unit_cost = (
                    float(unit_cost_series[t]) if t < len(unit_cost_series) else 0.0
                )
                cost_coef = -unit_cost * units_per_sku * multiplier
                rows.append(
                    {
                        "term": "component_cost",
                        "keys": {
                            "resource": resource_id,
                            "contract": contract_id,
                            "t": t,
                            "period": period,
                        },
                        "coef": cost_coef,
                        "var": "ship",
                        "value": ship_value,
                        "contribution": cost_coef * ship_value,
                    }
                )
    return rows


def build_bottlenecks(con_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_resource: Dict[str, List[Dict[str, Any]]] = {}
    for row in con_rows:
        if row.get("family") != "capacity":
            continue
        by_resource.setdefault(row["resource"], []).append(row)

    rows: List[Dict[str, Any]] = []
    for resource_id in sorted(by_resource.keys()):
        max_util: Optional[float] = None
        first_binding_t: Optional[int] = None
        first_binding_period: Optional[str] = None
        for row in by_resource[resource_id]:
            util = row.get("utilization")
            if util is not None:
                max_util = util if max_util is None or util > max_util else max_util
            if first_binding_t is None:
                slack = row.get("slack")
                if slack is not None and slack <= 1e-6:
                    first_binding_t = row.get("t")
                    first_binding_period = row.get("period")
        rows.append(
            {
                "resource": resource_id,
                "first_binding_t": first_binding_t,
                "first_binding_period": first_binding_period,
                "max_utilization": max_util,
            }
        )
    return rows


def write_evidence(
    out_dir: str, instance: Dict[str, Any], results: Dict[str, Any]
) -> Dict[str, Any]:
    evidence_dir = os.path.join(out_dir, "evidence")
    os.makedirs(evidence_dir, exist_ok=True)

    var_values = build_var_values(instance, results)
    con_rows = build_con_rows(instance, results)
    coefficients = build_coefficients(instance, results)
    obj_terms = build_obj_terms(instance, results)
    bottlenecks = build_bottlenecks(con_rows)

    _write_jsonl(os.path.join(evidence_dir, "var_values.jsonl"), var_values)
    _write_jsonl(os.path.join(evidence_dir, "con_rows.jsonl"), con_rows)
    _write_jsonl(os.path.join(evidence_dir, "coefficients.jsonl"), coefficients)
    _write_jsonl(os.path.join(evidence_dir, "obj_terms.jsonl"), obj_terms)
    _write_jsonl(os.path.join(evidence_dir, "bottlenecks.jsonl"), bottlenecks)

    return {"con_rows": con_rows, "bottlenecks": bottlenecks}
