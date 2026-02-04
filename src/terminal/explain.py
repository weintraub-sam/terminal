from __future__ import annotations

import json
from typing import Any, Dict, List

BINDING_THRESHOLD = 0.98


def build_explain(instance: Dict[str, Any], results: Dict[str, Any]) -> Dict[str, Any]:
    quarters = instance["quarters"]
    resources = instance["resources"]
    resource_ids = instance.get("resource_ids") or list(resources.keys())
    bom = instance["bom"]
    effective = results["effective_capacities"]
    production = results["produce"]
    budget_slack = results.get("budget_slack", {})

    utilization: Dict[str, List[float]] = {}
    binding: Dict[str, List[str]] = {}
    usage: Dict[str, List[float]] = {}
    slack: Dict[str, List[float]] = {}

    for resource_id in resource_ids:
        resource = resources[resource_id]
        kind = resource["kind"]
        capacity_series = effective[resource_id]
        usage_series: List[float] = []
        slack_series: List[float] = []
        units_per_sku = float(bom.get(resource_id, 0.0))
        for idx, capacity in enumerate(capacity_series):
            production_value = production[idx]
            if kind == "component":
                used = production_value * units_per_sku
            elif kind == "constraint":
                used = production_value
            else:
                used = 0.0
            usage_series.append(used)
            slack_series.append(capacity - used)
        usage[resource_id] = usage_series
        slack[resource_id] = slack_series

        if kind not in {"component", "constraint"}:
            continue
        util_series: List[float] = []
        binding_quarters: List[str] = []
        for idx, capacity in enumerate(capacity_series):
            if capacity <= 0:
                util = 0.0
            else:
                util = usage_series[idx] / capacity
            util_series.append(util)
            if util >= BINDING_THRESHOLD:
                binding_quarters.append(quarters[idx])
        utilization[resource_id] = util_series
        binding[resource_id] = binding_quarters

    explain = {
        "scenario_id": instance["scenario_id"],
        "risk_mode": instance["risk_mode"],
        "objective_name": results.get("objective_name"),
        "objective_definition": results.get("objective_definition"),
        "quarters": quarters,
        "selected_options": results["selected_options"],
        "total_demand": results["total_demand"],
        "produce": results["produce"],
        "ship": results["ship"],
        "ship_by_contract": results.get("ship_by_contract", {}),
        "backlog": results["backlog"],
        "total_revenue": results.get("total_revenue", 0.0),
        "revenue_by_contract": results.get("revenue_by_contract", {}),
        "revenue_by_quarter": results.get("revenue_by_quarter", []),
        "effective_capacities": results["effective_capacities"],
        "budget_slack": budget_slack,
        "usage": usage,
        "slack": slack,
        "utilization": utilization,
        "binding_resources": binding,
        "binding_threshold": BINDING_THRESHOLD,
        "slack_notes": {
            "budget": "Budget resources enforce nonnegative availability; slack shows deficit."
        },
        "assumptions": instance.get("manifest", {}).get("assumptions", []),
    }
    return explain


def write_explain(explain: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(explain, handle, indent=2, sort_keys=True)
