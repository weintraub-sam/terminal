from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

import pulp


def _choose_solver() -> pulp.LpSolver:
    highs = pulp.HiGHS_CMD(msg=False)
    if highs.available():
        return highs
    return pulp.PULP_CBC_CMD(msg=False)


def _quarter_index(quarters: List[str]) -> Dict[str, int]:
    return {q: i for i, q in enumerate(quarters)}


def _objective_definition(objective: str) -> str:
    if objective == "max_ship":
        return "maximize sum(ship[t])"
    if objective == "min_cum_backlog":
        return "minimize sum(backlog[t])"
    raise ValueError(f"Unsupported objective: {objective}")


def solve_instance(instance: Dict[str, Any]) -> Dict[str, Any]:
    quarters = instance["quarters"]
    horizon = len(quarters)
    range_horizon = range(horizon)
    q_index = _quarter_index(quarters)

    resources = instance["resources"]
    bom = instance["bom"]
    demand_contracts = instance["demand"]
    options = instance["options"]

    total_demand = [0.0 for _ in range_horizon]
    for contract in demand_contracts.values():
        for idx, units in enumerate(contract["units"]):
            total_demand[idx] += units

    component_resources = [rid for rid, r in resources.items() if r["kind"] == "component"]
    constraint_resources = [rid for rid, r in resources.items() if r["kind"] == "constraint"]
    budget_resources = [rid for rid, r in resources.items() if r["kind"] == "budget"]

    objective = (
        instance.get("objective")
        or instance.get("manifest", {}).get("objective")
        or "max_ship"
    )
    objective = str(objective).strip().lower()
    if objective == "max_ship":
        prob = pulp.LpProblem("capacity_desk", pulp.LpMaximize)
    elif objective == "min_cum_backlog":
        prob = pulp.LpProblem("capacity_desk", pulp.LpMinimize)
    else:
        raise ValueError(f"Unsupported objective: {objective}")

    produce_vars = pulp.LpVariable.dicts("produce", list(range_horizon), lowBound=0)
    ship_vars = pulp.LpVariable.dicts("ship", list(range_horizon), lowBound=0)
    backlog_vars = pulp.LpVariable.dicts("backlog", list(range_horizon), lowBound=0)

    start_vars = {}
    for option_id, option in options.items():
        earliest = q_index[option["earliest_start"]]
        latest = q_index[option["latest_start"]]
        for t in range_horizon:
            var = pulp.LpVariable(f"start_{option_id}_{t}", lowBound=0, upBound=1, cat="Binary")
            if t < earliest or t > latest:
                prob += var == 0
            start_vars[(option_id, t)] = var
        prob += pulp.lpSum(start_vars[(option_id, t)] for t in range_horizon) <= 1

    group_to_options: Dict[str, List[str]] = {}
    group_windows: Dict[str, Tuple[int, int]] = {}
    for option_id, option in options.items():
        group = option.get("exclusive_group")
        if group:
            group_to_options.setdefault(group, []).append(option_id)
            window = option.get("exclusive_window")
            if window:
                start = q_index[window["start"]]
                end = q_index[window["end"]]
                if group in group_windows:
                    current = group_windows[group]
                    group_windows[group] = (min(current[0], start), max(current[1], end))
                else:
                    group_windows[group] = (start, end)
    for group, option_ids in group_to_options.items():
        if group in group_windows:
            start, end = group_windows[group]
            prob += (
                pulp.lpSum(
                    start_vars[(option_id, t)]
                    for option_id in option_ids
                    for t in range(start, end + 1)
                )
                <= 1
            )
        else:
            prob += (
                pulp.lpSum(
                    start_vars[(option_id, t)] for option_id in option_ids for t in range_horizon
                )
                <= 1
            )

    for t in range_horizon:
        prob += ship_vars[t] == produce_vars[t]

    for t in range_horizon:
        if t == 0:
            prob += backlog_vars[t] == total_demand[t] - ship_vars[t]
        else:
            prob += backlog_vars[t] == backlog_vars[t - 1] + total_demand[t] - ship_vars[t]
        prob += backlog_vars[t] >= 0

    def _effective_capacity(resource_id: str, quarter: int) -> pulp.LpAffineExpression:
        base = resources[resource_id]["availability"][quarter]
        expr = base
        for option_id, option in options.items():
            series = option["deltas"].get(resource_id)
            if not series:
                continue
            for start in range_horizon:
                if quarter < start:
                    continue
                offset = quarter - start
                if offset >= len(series):
                    continue
                expr += start_vars[(option_id, start)] * series[offset]
        return expr

    for t in range_horizon:
        for component_id in component_resources:
            units_per_sku = float(bom.get(component_id, 0.0))
            if units_per_sku <= 0:
                continue
            prob += produce_vars[t] * units_per_sku <= _effective_capacity(component_id, t)
        for constraint_id in constraint_resources:
            prob += produce_vars[t] <= _effective_capacity(constraint_id, t)
        for budget_id in budget_resources:
            prob += _effective_capacity(budget_id, t) >= 0

    if objective == "max_ship":
        prob += pulp.lpSum(ship_vars[t] for t in range_horizon)
    else:
        prob += pulp.lpSum(backlog_vars[t] for t in range_horizon)

    solver = _choose_solver()
    prob.solve(solver)

    status = pulp.LpStatus[prob.status]
    produce = [pulp.value(produce_vars[t]) or 0.0 for t in range_horizon]
    shipped = [pulp.value(ship_vars[t]) or 0.0 for t in range_horizon]
    backlog_values = [pulp.value(backlog_vars[t]) or 0.0 for t in range_horizon]

    selected_options: Dict[str, Any] = {}
    for option_id in options.keys():
        chosen = None
        for t in range_horizon:
            if (
                pulp.value(start_vars[(option_id, t)])
                and pulp.value(start_vars[(option_id, t)]) > 0.5
            ):
                chosen = quarters[t]
                break
        selected_options[option_id] = chosen

    effective_capacities: Dict[str, List[float]] = {}
    for resource_id in resources.keys():
        effective_capacities[resource_id] = [
            float(pulp.value(_effective_capacity(resource_id, t)) or 0.0)
            for t in range_horizon
        ]

    results = {
        "status": status,
        "objective": float(pulp.value(prob.objective) or 0.0),
        "objective_name": objective,
        "objective_definition": _objective_definition(objective),
        "quarters": quarters,
        "total_demand": total_demand,
        "produce": produce,
        "ship": shipped,
        "backlog": backlog_values,
        "selected_options": selected_options,
        "effective_capacities": effective_capacities,
    }
    return results


def write_results(results: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, sort_keys=True)
