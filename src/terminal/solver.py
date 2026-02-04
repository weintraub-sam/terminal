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
        return "maximize sum(ship[c,t] * priority_weight[c])"
    if objective == "min_cum_backlog":
        return "minimize sum(backlog[c,t] * priority_weight[c])"
    if objective == "max_revenue":
        return "maximize sum(ship[c,t] * unit_revenue[c,t]) - sum(backlog[c,t] * late_penalty[c,t])"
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

    resource_ids = sorted(resources.keys())
    contract_ids = sorted(demand_contracts.keys())
    option_ids = sorted(options.keys())

    total_demand = [0.0 for _ in range_horizon]
    for contract_id in contract_ids:
        contract = demand_contracts[contract_id]
        for idx, units in enumerate(contract["units"]):
            total_demand[idx] += units

    unit_revenue: Dict[str, List[float]] = {}
    late_penalty: Dict[str, List[float]] = {}
    for contract_id in contract_ids:
        prices = demand_contracts[contract_id].get("unit_revenue")
        if not prices:
            prices = [1.0 for _ in range_horizon]
        unit_revenue[contract_id] = prices
        penalties = demand_contracts[contract_id].get("late_penalty")
        if not penalties:
            penalties = [0.0 for _ in range_horizon]
        late_penalty[contract_id] = penalties

    component_resources = [rid for rid in resource_ids if resources[rid]["kind"] == "component"]
    constraint_resources = [rid for rid in resource_ids if resources[rid]["kind"] == "constraint"]
    budget_resources = [rid for rid in resource_ids if resources[rid]["kind"] == "budget"]

    def _resource_multiplier(contract_id: str, resource_id: str) -> float:
        multipliers = demand_contracts[contract_id].get("resource_multipliers", {})
        return float(multipliers.get(resource_id, 1.0))

    def _priority_weight(contract_id: str) -> float:
        return float(demand_contracts[contract_id].get("priority_weight", 1.0))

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
    elif objective == "max_revenue":
        prob = pulp.LpProblem("capacity_desk", pulp.LpMaximize)
    else:
        raise ValueError(f"Unsupported objective: {objective}")

    ship_vars = pulp.LpVariable.dicts("ship", list(range_horizon), lowBound=0)

    ship_contract_vars: Dict[Tuple[str, int], pulp.LpVariable] = {}
    backlog_contract_vars: Dict[Tuple[str, int], pulp.LpVariable] = {}
    for contract_id in contract_ids:
        contract = demand_contracts[contract_id]
        for t in range_horizon:
            ship_var = pulp.LpVariable(f"ship_{contract_id}_{t}", lowBound=0)
            prob += ship_var <= contract["units"][t]
            ship_contract_vars[(contract_id, t)] = ship_var
            backlog_contract_vars[(contract_id, t)] = pulp.LpVariable(
                f"backlog_{contract_id}_{t}", lowBound=0
            )

    for t in range_horizon:
        prob += ship_vars[t] == pulp.lpSum(
            ship_contract_vars[(contract_id, t)] for contract_id in contract_ids
        )

    for contract_id in contract_ids:
        contract = demand_contracts[contract_id]
        for t in range_horizon:
            if t == 0:
                prob += (
                    backlog_contract_vars[(contract_id, t)]
                    == contract["units"][t] - ship_contract_vars[(contract_id, t)]
                )
            else:
                prob += (
                    backlog_contract_vars[(contract_id, t)]
                    == backlog_contract_vars[(contract_id, t - 1)]
                    + contract["units"][t]
                    - ship_contract_vars[(contract_id, t)]
                )

    start_vars = {}
    for option_id in option_ids:
        option = options[option_id]
        earliest = q_index[option["earliest_start"]]
        latest = q_index[option["latest_start"]]
        for t in range_horizon:
            var = pulp.LpVariable(f"start_{option_id}_{t}", lowBound=0, upBound=1, cat="Binary")
            if t < earliest or t > latest:
                prob += var == 0
            start_vars[(option_id, t)] = var
        prob += pulp.lpSum(start_vars[(option_id, t)] for t in range_horizon) <= 1

    group_to_options: Dict[str, List[str]] = {}
    for option_id in option_ids:
        option = options[option_id]
        group = option.get("exclusive_group")
        if group:
            group_to_options.setdefault(group, []).append(option_id)
    for group, group_option_ids in group_to_options.items():
        prob += (
            pulp.lpSum(
                start_vars[(option_id, t)]
                for option_id in group_option_ids
                for t in range_horizon
            )
            <= 1
        )

    for option_id in option_ids:
        option = options[option_id]
        for required_id in option.get("requires", []) or []:
            for t in range_horizon:
                prob += start_vars[(option_id, t)] <= pulp.lpSum(
                    start_vars[(required_id, tau)] for tau in range(0, t + 1)
                )

    def _effective_capacity(resource_id: str, quarter: int) -> pulp.LpAffineExpression:
        base = resources[resource_id]["availability"][quarter]
        expr = base
        for option_id in option_ids:
            option = options[option_id]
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
            prob += (
                pulp.lpSum(
                    ship_contract_vars[(contract_id, t)]
                    * units_per_sku
                    * _resource_multiplier(contract_id, component_id)
                    for contract_id in contract_ids
                )
                <= _effective_capacity(component_id, t)
            )
        for constraint_id in constraint_resources:
            prob += (
                pulp.lpSum(
                    ship_contract_vars[(contract_id, t)]
                    * _resource_multiplier(contract_id, constraint_id)
                    for contract_id in contract_ids
                )
                <= _effective_capacity(constraint_id, t)
            )
        for budget_id in budget_resources:
            prob += _effective_capacity(budget_id, t) >= 0

    if objective == "max_ship":
        primary_expr = pulp.lpSum(
            ship_contract_vars[(contract_id, t)] * _priority_weight(contract_id)
            for contract_id in contract_ids
            for t in range_horizon
        )
    elif objective == "min_cum_backlog":
        primary_expr = pulp.lpSum(
            backlog_contract_vars[(contract_id, t)] * _priority_weight(contract_id)
            for contract_id in contract_ids
            for t in range_horizon
        )
    else:
        primary_expr = (
            pulp.lpSum(
                ship_contract_vars[(contract_id, t)]
                * unit_revenue[contract_id][t]
                for contract_id in contract_ids
                for t in range_horizon
            )
            - pulp.lpSum(
                backlog_contract_vars[(contract_id, t)]
                * late_penalty[contract_id][t]
                for contract_id in contract_ids
                for t in range_horizon
            )
        )

    prob.setObjective(primary_expr)

    solver = _choose_solver()
    prob.solve(solver)

    status = pulp.LpStatus[prob.status]
    primary_value = float(pulp.value(primary_expr) or 0.0)

    shipped = [pulp.value(ship_vars[t]) or 0.0 for t in range_horizon]

    ship_by_contract: Dict[str, List[float]] = {}
    backlog_by_contract: Dict[str, List[float]] = {}
    for contract_id in contract_ids:
        ship_by_contract[contract_id] = [
            pulp.value(ship_contract_vars[(contract_id, t)]) or 0.0 for t in range_horizon
        ]
        backlog_by_contract[contract_id] = [
            pulp.value(backlog_contract_vars[(contract_id, t)]) or 0.0 for t in range_horizon
        ]

    backlog_total = [
        sum(backlog_by_contract[contract_id][t] for contract_id in contract_ids)
        for t in range_horizon
    ]

    selected_options: Dict[str, Any] = {}
    for option_id in option_ids:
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
    for resource_id in resource_ids:
        effective_capacities[resource_id] = [
            float(pulp.value(_effective_capacity(resource_id, t)) or 0.0)
            for t in range_horizon
        ]

    total_revenue = 0.0
    total_penalty = 0.0
    revenue_by_contract: Dict[str, float] = {}
    penalty_by_contract: Dict[str, float] = {}
    revenue_by_quarter = [0.0 for _ in range_horizon]
    penalty_by_quarter = [0.0 for _ in range_horizon]
    for contract_id in contract_ids:
        prices = unit_revenue[contract_id]
        penalties = late_penalty[contract_id]
        shipped_contract = ship_by_contract[contract_id]
        backlog_contract = backlog_by_contract[contract_id]
        contract_revenue = 0.0
        contract_penalty = 0.0
        for idx in range_horizon:
            value = shipped_contract[idx] * prices[idx]
            penalty = backlog_contract[idx] * penalties[idx]
            contract_revenue += value
            contract_penalty += penalty
            revenue_by_quarter[idx] += value
            penalty_by_quarter[idx] += penalty
        revenue_by_contract[contract_id] = contract_revenue
        penalty_by_contract[contract_id] = contract_penalty
        total_revenue += contract_revenue
        total_penalty += contract_penalty

    results = {
        "status": status,
        "objective": primary_value,
        "objective_name": objective,
        "objective_definition": _objective_definition(objective),
        "quarters": quarters,
        "total_demand": total_demand,
        "ship": shipped,
        "ship_by_contract": ship_by_contract,
        "backlog": backlog_total,
        "backlog_by_contract": backlog_by_contract,
        "total_revenue": total_revenue,
        "total_penalty": total_penalty,
        "net_value": total_revenue - total_penalty,
        "revenue_by_contract": revenue_by_contract,
        "penalty_by_contract": penalty_by_contract,
        "revenue_by_quarter": revenue_by_quarter,
        "penalty_by_quarter": penalty_by_quarter,
        "selected_options": selected_options,
        "effective_capacities": effective_capacities,
    }
    return results


def write_results(results: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(results, handle, indent=2, sort_keys=True)
