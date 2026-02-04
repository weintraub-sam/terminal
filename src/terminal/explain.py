from __future__ import annotations

import json
from typing import Any, Dict, List


def build_explain(instance: Dict[str, Any], results: Dict[str, Any]) -> Dict[str, Any]:
    quarters = instance["quarters"]
    resources = instance["resources"]
    bom = instance["bom"]
    effective = results["effective_capacities"]
    production = results["produce"]

    utilization: Dict[str, List[float]] = {}
    binding: Dict[str, List[str]] = {}
    usage: Dict[str, List[float]] = {}
    slack: Dict[str, List[float]] = {}
    binding_threshold = 0.98

    for resource_id, resource in resources.items():
        kind = resource["kind"]
        series = effective[resource_id]
        usage_series: List[float] = []
        slack_series: List[float] = []
        units_per_sku = float(bom.get(resource_id, 0.0))
        for idx, capacity in enumerate(series):
            if kind == "component":
                used = production[idx] * units_per_sku
            elif kind == "constraint":
                used = production[idx]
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
        for idx, capacity in enumerate(series):
            if capacity <= 0:
                util = 0.0
            else:
                if kind == "component":
                    util = (production[idx] * units_per_sku) / capacity
                else:
                    util = production[idx] / capacity
            util_series.append(util)
            if util >= binding_threshold:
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
        "backlog": results["backlog"],
        "effective_capacities": results["effective_capacities"],
        "usage": usage,
        "slack": slack,
        "utilization": utilization,
        "binding_resources": binding,
        "binding_threshold": binding_threshold,
        "slack_notes": {
            "budget": "Reported as net available budget (effective capacity)."
        },
        "assumptions": instance.get("manifest", {}).get("assumptions", []),
    }
    return explain


def write_explain(explain: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(explain, handle, indent=2, sort_keys=True)
