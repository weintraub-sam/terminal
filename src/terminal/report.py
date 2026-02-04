from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _resolve_paths(
    run_dir: Optional[str],
    instance_path: Optional[str],
    results_path: Optional[str],
) -> Tuple[str, str]:
    if run_dir:
        if instance_path or results_path:
            raise ValueError("Use run_dir or explicit instance/results paths, not both.")
        instance_path = os.path.join(run_dir, "instance.json")
        results_path = os.path.join(run_dir, "results.json")

    if not instance_path or not results_path:
        raise ValueError("Missing instance/results path.")

    if not os.path.exists(instance_path):
        raise FileNotFoundError(f"Missing instance file: {instance_path}")
    if not os.path.exists(results_path):
        raise FileNotFoundError(f"Missing results file: {results_path}")

    return instance_path, results_path


def load_run(
    run_dir: Optional[str] = None,
    instance_path: Optional[str] = None,
    results_path: Optional[str] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], str, str]:
    instance_path, results_path = _resolve_paths(run_dir, instance_path, results_path)
    return _load_json(instance_path), _load_json(results_path), instance_path, results_path


def _series_sum(values: Iterable[float]) -> float:
    total = 0.0
    for value in values:
        total += float(value)
    return total


def _periods(instance: Dict[str, Any], results: Dict[str, Any]) -> List[str]:
    return results.get("periods") or instance["periods"]


def compute_resource_usage(
    instance: Dict[str, Any],
    results: Dict[str, Any],
) -> Dict[str, List[float]]:
    periods = _periods(instance, results)
    demand = instance["demand"]
    resources = instance["resources"]
    bom = instance.get("bom", {})
    ship_by_contract = results.get("ship_by_contract", {})

    usage: Dict[str, List[float]] = {}
    for resource_id, resource in resources.items():
        kind = resource.get("kind")
        if kind not in ("component", "constraint"):
            continue
        usage_series: List[float] = []
        for t in range(len(periods)):
            total = 0.0
            for contract_id, contract in demand.items():
                ship_series = ship_by_contract.get(contract_id, [])
                if t >= len(ship_series):
                    continue
                ship = float(ship_series[t])
                multiplier = float(
                    contract.get("resource_multipliers", {}).get(resource_id, 1.0)
                )
                if kind == "component":
                    units = float(bom.get(resource_id, 0.0))
                    total += ship * units * multiplier
                else:
                    total += ship * multiplier
            usage_series.append(total)
        usage[resource_id] = usage_series
    return usage


def _compute_utilization_and_slack(
    usage: Dict[str, List[float]],
    capacities: Dict[str, List[float]],
) -> Tuple[Dict[str, List[Optional[float]]], Dict[str, List[Optional[float]]]]:
    utilization: Dict[str, List[Optional[float]]] = {}
    slack: Dict[str, List[Optional[float]]] = {}
    for resource_id, series in usage.items():
        cap_series = capacities.get(resource_id)
        if not cap_series:
            continue
        util_series: List[Optional[float]] = []
        slack_series: List[Optional[float]] = []
        for used, cap in zip(series, cap_series):
            cap_value = float(cap)
            util_series.append((used / cap_value) if cap_value else None)
            slack_series.append(cap_value - used)
        utilization[resource_id] = util_series
        slack[resource_id] = slack_series
    return utilization, slack


def _compute_bottlenecks(
    periods: List[str],
    slack: Dict[str, List[Optional[float]]],
    utilization: Dict[str, List[Optional[float]]],
) -> Tuple[List[Dict[str, Any]], Dict[str, int], Optional[str]]:
    bottleneck_by_period = []
    for idx, period in enumerate(periods):
        min_resource = None
        min_slack = None
        min_util = None
        for resource_id, slack_series in slack.items():
            if idx >= len(slack_series):
                continue
            value = slack_series[idx]
            if value is None:
                continue
            if min_slack is None or value < min_slack:
                min_slack = value
                min_resource = resource_id
                util_series = utilization.get(resource_id, [])
                min_util = util_series[idx] if idx < len(util_series) else None
        if min_resource is not None:
            bottleneck_by_period.append(
                {
                    "period": period,
                    "resource": min_resource,
                    "slack": min_slack,
                    "utilization": min_util,
                }
            )

    bottleneck_counts: Dict[str, int] = {}
    for entry in bottleneck_by_period:
        resource = entry["resource"]
        bottleneck_counts[resource] = bottleneck_counts.get(resource, 0) + 1

    primary_bottleneck = None
    if bottleneck_counts:
        primary_bottleneck = max(bottleneck_counts.items(), key=lambda item: item[1])[0]

    return bottleneck_by_period, bottleneck_counts, primary_bottleneck


def _objective_terms(
    instance: Dict[str, Any],
    results: Dict[str, Any],
) -> Dict[str, Any]:
    periods = _periods(instance, results)
    objective_name = results.get("objective_name") or instance.get("objective")
    objective_definition = results.get("objective_definition")
    direction = "maximize" if objective_name in ("max_ship", "max_revenue") else "minimize"

    if objective_name == "max_ship":
        weights = {
            cid: float(instance["demand"][cid].get("priority_weight", 1.0))
            for cid in instance["demand"].keys()
        }
        ship_by_contract = results.get("ship_by_contract", {})
        weighted_by_contract: Dict[str, List[float]] = {}
        for cid, series in ship_by_contract.items():
            weighted_by_contract[cid] = [float(value) * weights.get(cid, 1.0) for value in series]
        by_period = [
            sum(weighted_by_contract[cid][idx] for cid in weighted_by_contract)
            for idx in range(len(periods))
        ]
        return {
            "name": "max_ship",
            "direction": direction,
            "definition": objective_definition,
            "total": results.get("objective"),
            "by_period": by_period,
            "by_contract": {
                cid: {"series": series, "total": _series_sum(series)}
                for cid, series in weighted_by_contract.items()
            },
        }

    if objective_name == "min_cum_backlog":
        weights = {
            cid: float(instance["demand"][cid].get("priority_weight", 1.0))
            for cid in instance["demand"].keys()
        }
        backlog_by_contract = results.get("backlog_by_contract", {})
        weighted_by_contract: Dict[str, List[float]] = {}
        for cid, series in backlog_by_contract.items():
            weighted_by_contract[cid] = [float(value) * weights.get(cid, 1.0) for value in series]
        by_period = [
            sum(weighted_by_contract[cid][idx] for cid in weighted_by_contract)
            for idx in range(len(periods))
        ]
        return {
            "name": "min_cum_backlog",
            "direction": direction,
            "definition": objective_definition,
            "total": results.get("objective"),
            "by_period": by_period,
            "by_contract": {
                cid: {"series": series, "total": _series_sum(series)}
                for cid, series in weighted_by_contract.items()
            },
        }

    revenue_by_period = results.get("revenue_by_period", [])
    penalty_by_period = results.get("penalty_by_period", [])
    cost_by_period = results.get("cost_by_period", [])
    net_by_period = [
        float(rev) - float(pen) - float(cost)
        for rev, pen, cost in zip(revenue_by_period, penalty_by_period, cost_by_period)
    ]
    return {
        "name": "max_revenue",
        "direction": direction,
        "definition": objective_definition,
        "total": results.get("objective"),
        "by_period": net_by_period,
        "components": [
            {
                "label": "Revenue",
                "series": [float(value) for value in revenue_by_period],
                "total": _series_sum(revenue_by_period),
            },
            {
                "label": "Penalty",
                "series": [float(value) for value in penalty_by_period],
                "total": _series_sum(penalty_by_period),
            },
            {
                "label": "Component Cost",
                "series": [float(value) for value in cost_by_period],
                "total": _series_sum(cost_by_period),
            },
            {
                "label": "Net",
                "series": net_by_period,
                "total": _series_sum(net_by_period),
            },
        ],
    }


def _constraint_rows(
    instance: Dict[str, Any],
    results: Dict[str, Any],
    usage: Dict[str, List[float]],
) -> List[Dict[str, Any]]:
    periods = _periods(instance, results)
    resources = instance["resources"]
    capacities = results.get("effective_capacities", {})

    rows: List[Dict[str, Any]] = []
    for resource_id, resource in resources.items():
        kind = resource.get("kind")
        if kind in ("component", "constraint"):
            series = usage.get(resource_id, [0.0 for _ in periods])
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            for idx, period in enumerate(periods):
                lhs = float(series[idx])
                rhs = float(cap_series[idx])
                rows.append(
                    {
                        "resource": resource_id,
                        "kind": kind,
                        "period": period,
                        "lhs": lhs,
                        "rhs": rhs,
                        "slack": rhs - lhs,
                        "utilization": (lhs / rhs) if rhs else None,
                    }
                )
        elif kind == "budget":
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            for idx, period in enumerate(periods):
                rhs = float(cap_series[idx])
                rows.append(
                    {
                        "resource": resource_id,
                        "kind": kind,
                        "period": period,
                        "lhs": 0.0,
                        "rhs": rhs,
                        "slack": rhs,
                        "utilization": None,
                    }
                )
        elif kind == "stock":
            cap_series = capacities.get(resource_id, [0.0 for _ in periods])
            cumulative = 0.0
            for idx, period in enumerate(periods):
                cumulative += float(cap_series[idx])
                rows.append(
                    {
                        "resource": resource_id,
                        "kind": kind,
                        "period": period,
                        "lhs": 0.0,
                        "rhs": cumulative,
                        "slack": cumulative,
                        "utilization": None,
                    }
                )
    return rows


def build_report_data(instance: Dict[str, Any], results: Dict[str, Any]) -> Dict[str, Any]:
    periods = _periods(instance, results)
    manifest = instance.get("manifest", {}) or {}

    usage = compute_resource_usage(instance, results)
    utilization, slack = _compute_utilization_and_slack(usage, results.get("effective_capacities", {}))
    bottleneck_by_period, bottleneck_counts, primary_bottleneck = _compute_bottlenecks(
        periods, slack, utilization
    )

    report = {
        "meta": {
            "scenario_id": instance.get("scenario_id") or manifest.get("scenario_id"),
            "generated_at": manifest.get("generated_at")
            or datetime.now(timezone.utc).isoformat(),
            "status": results.get("status"),
            "objective": results.get("objective_name") or instance.get("objective"),
            "objective_definition": results.get("objective_definition")
            or manifest.get("objective_definition"),
            "book_path": manifest.get("book_path"),
            "scenario_path": manifest.get("scenario_path"),
        },
        "periods": periods,
        "inputs": {
            "assumptions": instance.get("assumptions", []),
            "model_assumptions": instance.get("model_assumptions", []),
            "resources": instance.get("resources", {}),
            "demand": instance.get("demand", {}),
            "options": instance.get("options", {}),
            "bom": instance.get("bom", {}),
        },
        "outputs": {
            "total_demand": results.get("total_demand", []),
            "ship": results.get("ship", []),
            "ship_by_contract": results.get("ship_by_contract", {}),
            "backlog": results.get("backlog", []),
            "backlog_by_contract": results.get("backlog_by_contract", {}),
            "accepted_contracts": results.get("accepted_contracts", {}),
            "selected_options": results.get("selected_options", {}),
            "effective_capacities": results.get("effective_capacities", {}),
        },
        "derived": {
            "resource_usage": usage,
            "resource_utilization": utilization,
            "resource_slack": slack,
            "bottleneck_by_period": bottleneck_by_period,
            "bottleneck_counts": bottleneck_counts,
            "primary_bottleneck": primary_bottleneck,
            "total_ship": _series_sum(results.get("ship", [])),
            "end_backlog": (results.get("backlog") or [0])[-1],
        },
        "objective": _objective_terms(instance, results),
        "financials": {
            "total_revenue": results.get("total_revenue"),
            "total_penalty": results.get("total_penalty"),
            "total_cost": results.get("total_cost"),
            "net_value": results.get("net_value"),
            "revenue_by_contract": results.get("revenue_by_contract", {}),
            "penalty_by_contract": results.get("penalty_by_contract", {}),
            "cost_by_contract": results.get("cost_by_contract", {}),
            "revenue_by_period": results.get("revenue_by_period", []),
            "penalty_by_period": results.get("penalty_by_period", []),
            "cost_by_period": results.get("cost_by_period", []),
            "cost_by_resource": results.get("cost_by_resource", {}),
        },
        "constraints": _constraint_rows(instance, results, usage),
    }
    return report


def write_report_data_json(report_data: Dict[str, Any], output_path: str) -> None:
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(report_data, handle, indent=2)


def _default_view_spec(title: str) -> Dict[str, Any]:
    return {
        "title": title,
        "sections": [
            {
                "title": "Overview",
                "blocks": [
                    {
                        "type": "RunSelector",
                        "props": {"showBaseline": True},
                    },
                    {
                        "type": "KpiGrid",
                        "props": {
                            "items": [
                                {"label": "Total Ship", "path": "derived.total_ship", "format": "compact", "unit": "units"},
                                {"label": "End Backlog", "path": "derived.end_backlog", "format": "compact", "unit": "units"},
                                {"label": "Total Revenue", "path": "financials.total_revenue", "format": "compact", "unit": "value"},
                                {"label": "Objective Value", "path": "objective.total", "format": "compact", "unit": "objective"},
                                {"label": "Primary Bottleneck", "path": "derived.primary_bottleneck", "format": "raw", "unit": "resource"},
                            ]
                        },
                    },
                    {"type": "RunComparisonTable", "props": {}},
                ],
            },
            {
                "title": "Throughput & Backlog",
                "blocks": [
                    {
                        "type": "TimeSeries",
                        "props": {
                            "title": "Demand vs Shipments (Backlog on Secondary Axis)",
                            "series": [
                                {"label": "Demand", "path": "outputs.total_demand", "kind": "line"},
                                {"label": "Ship", "path": "outputs.ship", "kind": "line"},
                                {"label": "Backlog", "path": "outputs.backlog", "kind": "bar", "yaxis": "y2"},
                            ],
                            "yaxis": "Units",
                            "yaxis2": "Backlog",
                        },
                    }
                ],
            },
            {
                "title": "Capacity & Utilization",
                "blocks": [
                    {
                        "type": "ResourceTimeseries",
                        "props": {
                            "title": "Capacity vs Usage",
                            "capacityPath": "outputs.effective_capacities",
                            "usagePath": "derived.resource_usage",
                            "yaxis": "Units",
                        },
                    },
                    {
                        "type": "ResourceUtilization",
                        "props": {
                            "title": "Resource Utilization",
                            "utilizationPath": "derived.resource_utilization",
                            "yaxis": "Usage / Capacity",
                        },
                    },
                {
                    "type": "Heatmap",
                    "props": {
                        "title": "Constraint Utilization Heatmap",
                        "path": "derived.resource_utilization",
                    },
                    "span": 2,
                },
                ],
            },
            {
                "title": "Objective Inspection",
                "blocks": [
                    {"type": "ObjectiveBreakdown", "props": {}},
                ],
            },
            {
                "title": "Constraint Inspection",
                "blocks": [
                    {"type": "ConstraintTable", "props": {}},
                ],
            },
            {
                "title": "Decisions",
                "blocks": [
                    {"type": "OptionTimeline", "props": {}},
                    {"type": "ContractPanel", "props": {}},
                    {"type": "BottleneckRunHeatmap", "props": {}},
                ],
            },
        ],
    }


def build_report_view(title: str) -> Dict[str, Any]:
    return _default_view_spec(title)


def write_report_view_json(
    output_path: str,
    view_spec: Optional[Dict[str, Any]] = None,
    title: str = "Scenario Report",
) -> None:
    if view_spec is None:
        view_spec = build_report_view(title)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(view_spec, handle, indent=2)


def load_runs_manifest(runs_path: str, base_dir: str) -> Optional[Dict[str, Any]]:
    if not os.path.exists(runs_path):
        return None
    manifest = _load_json(runs_path)
    runs_payload = []
    for run in manifest.get("runs", []):
        data_path = run.get("data")
        if not data_path:
            continue
        abs_path = data_path
        if not os.path.isabs(abs_path):
            abs_path = os.path.join(base_dir, data_path)
        if not os.path.exists(abs_path):
            continue
        data = _load_json(abs_path)
        label = run.get("label") or run.get("id") or os.path.basename(abs_path)
        run_id = run.get("id") or label
        runs_payload.append({"id": run_id, "label": label, "data": data})
    if not runs_payload:
        return None
    return {
        "runs": runs_payload,
        "active": manifest.get("active"),
        "baseline": manifest.get("baseline"),
    }


def write_report_html(
    output_path: str,
    title: str = "Scenario Report",
    report_data: Optional[Dict[str, Any]] = None,
    view_spec: Optional[Dict[str, Any]] = None,
    runs_manifest: Optional[Dict[str, Any]] = None,
) -> None:
    if report_data is None:
        report_data = {}
    if view_spec is None:
        view_spec = build_report_view(title)
    html = """<!doctype html>
<html lang=\"en\">
<head>
  <meta charset=\"utf-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
  <title>__TITLE__</title>
  <link href=\"https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;600&display=swap\" rel=\"stylesheet\" />
  <link href=\"https://unpkg.com/tabulator-tables@6.2.4/dist/css/tabulator.min.css\" rel=\"stylesheet\" />
  <style>
    :root {
      --ink: #e4e7eb;
      --muted: #9aa4b2;
      --surface: #1c1f23;
      --surface-2: #252a30;
      --panel: #20252b;
      --border: #303742;
      --accent: #ffb000;
      --accent-2: #5aa9e6;
      --danger: #e0453a;
      --grid: rgba(255, 255, 255, 0.04);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "IBM Plex Sans", sans-serif;
      color: var(--ink);
      background:
        linear-gradient(0deg, var(--grid) 1px, transparent 1px),
        linear-gradient(90deg, var(--grid) 1px, transparent 1px),
        radial-gradient(circle at top left, rgba(255, 176, 0, 0.08), transparent 35%),
        #14171b;
      background-size: 28px 28px, 28px 28px, 100% 100%, auto;
    }
    .container {
      max-width: 1280px;
      margin: 24px auto 80px;
      padding: 0 20px;
    }
    header.hero {
      border: 1px solid var(--border);
      background: linear-gradient(135deg, #1a1e23, #232a31 60%, #1d2228);
      padding: 24px;
      border-radius: 18px;
      box-shadow: 0 20px 40px rgba(0, 0, 0, 0.45);
    }
    .hero .title {
      font-size: 28px;
      font-weight: 600;
      margin: 8px 0 12px;
    }
    .hero .meta {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      color: var(--muted);
      font-size: 13px;
    }
    .pill {
      border: 1px solid var(--border);
      background: var(--surface-2);
      padding: 6px 10px;
      border-radius: 999px;
    }
    section {
      margin-top: 24px;
    }
    .section-title {
      font-size: 12px;
      font-weight: 600;
      margin-bottom: 12px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.18em;
      border-left: 3px solid var(--accent);
      padding-left: 10px;
    }
    .grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 16px;
    }
    .grid .span-2 {
      grid-column: 1 / -1;
    }
    .grid .span-3 {
      grid-column: 1 / -1;
    }
    .card {
      border: 1px solid var(--border);
      background: var(--panel);
      border-radius: 16px;
      padding: 16px;
      box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.02);
    }
    .card-title {
      font-size: 14px;
      font-weight: 600;
      color: #f0f3f6;
      margin-bottom: 8px;
    }
    .card-subtitle {
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 8px;
    }
    .definition {
      font-size: 11px;
      color: var(--muted);
      line-height: 1.4;
      margin-bottom: 10px;
      white-space: normal;
      word-break: break-word;
    }
    .chart {
      width: 100%;
      min-height: 280px;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
      margin-top: 12px;
    }
    .kpi {
      border: 1px solid var(--border);
      background: #1d2228;
      border-radius: 12px;
      padding: 12px;
    }
    .kpi .label {
      text-transform: uppercase;
      font-size: 11px;
      color: var(--muted);
      letter-spacing: 0.08em;
    }
    .kpi .value {
      font-size: 22px;
      margin-top: 6px;
      font-weight: 600;
    }
    .kpi .unit {
      font-size: 11px;
      color: var(--muted);
    }
    .control-row {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      margin-bottom: 12px;
    }
    .resource-filter {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .resource-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 8px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: #1a1f25;
      font-size: 12px;
      color: var(--ink);
    }
    .resource-chip input {
      accent-color: var(--accent-2);
    }
    select[multiple] {
      min-width: 140px;
      min-height: 120px;
      padding: 6px;
    }
    select, button {
      background: var(--surface-2);
      color: var(--ink);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 10px;
      font-size: 13px;
      font-family: "IBM Plex Sans", sans-serif;
    }
    button {
      cursor: pointer;
    }
    .muted {
      color: var(--muted);
      font-size: 12px;
    }
    .table {
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }
    .table th, .table td {
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      text-align: left;
    }
    .table th {
      text-transform: uppercase;
      font-size: 11px;
      letter-spacing: 0.08em;
      color: var(--muted);
    }
    .tag {
      display: inline-flex;
      align-items: center;
      padding: 4px 8px;
      border-radius: 999px;
      background: rgba(255, 176, 0, 0.15);
      color: var(--accent);
      font-size: 12px;
      margin: 4px 6px 0 0;
    }
    .mono {
      font-family: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    .tabulator {
      background: var(--panel);
      color: var(--ink);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }
    .tabulator .tabulator-header {
      background: var(--surface-2);
      color: var(--muted);
      border-bottom: 1px solid var(--border);
    }
    .tabulator .tabulator-header .tabulator-col {
      background: transparent;
      border-right: 1px solid var(--border);
    }
    .tabulator .tabulator-row {
      background: #1a1f25;
      color: var(--ink);
      border-bottom: 1px solid var(--border);
    }
    .tabulator .tabulator-row.tabulator-row-even {
      background: #1f252c;
    }
    .tabulator .tabulator-cell {
      border-right: 1px solid var(--border);
    }
    .tabulator .tabulator-row.tabulator-selected {
      background: rgba(90, 169, 230, 0.25);
    }
  </style>
</head>
<body>
  <div class=\"container\">
    <header class=\"hero\" id=\"hero\"></header>
    <div id=\"app\"></div>
  </div>

  <script src=\"https://cdn.plot.ly/plotly-2.30.0.min.js\"></script>
  <script src=\"https://unpkg.com/tabulator-tables@6.2.4/dist/js/tabulator.min.js\"></script>
  <script>
    window.__REPORT_DATA__ = __REPORT_DATA_JSON__;
    window.__REPORT_VIEW__ = __REPORT_VIEW_JSON__;
    window.__RUNS_MANIFEST__ = __REPORT_RUNS_JSON__;
  </script>
  <script>
    const REPORT_DATA = window.__REPORT_DATA__;
    const REPORT_VIEW = window.__REPORT_VIEW__;
    const RUNS_MANIFEST = window.__RUNS_MANIFEST__;
    const PALETTE = ["#5aa9e6", "#ffb000", "#8bd17c", "#e0453a", "#9b5de5", "#52b788"];
    const PLOTLY_CONFIG = { displaylogo: false, responsive: true, displayModeBar: "hover" };

    const fmtCompact = (value) => {
      if (value === null || value === undefined || Number.isNaN(value)) return "-";
      const abs = Math.abs(value);
      if (abs >= 1e9) return (value / 1e9).toFixed(1) + "B";
      if (abs >= 1e6) return (value / 1e6).toFixed(1) + "M";
      if (abs >= 1e3) return (value / 1e3).toFixed(1) + "k";
      return Math.round(value).toLocaleString();
    };

    const fmtFloat = (value) => {
      if (value === null || value === undefined || Number.isNaN(value)) return "-";
      return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
    };

    const getPath = (obj, path) => {
      if (!path) return undefined;
      return path.split(".").reduce((acc, key) => (acc ? acc[key] : undefined), obj);
    };

    const createEl = (tag, className, text) => {
      const el = document.createElement(tag);
      if (className) el.className = className;
      if (text !== undefined) el.textContent = text;
      return el;
    };

    const state = {
      runs: [],
      activeRunId: null,
      baselineRunId: null,
      view: null,
      resourceSelection: {},
    };

    function loadRuns() {
      if (RUNS_MANIFEST && Array.isArray(RUNS_MANIFEST.runs) && RUNS_MANIFEST.runs.length) {
        state.runs = RUNS_MANIFEST.runs;
        state.activeRunId = RUNS_MANIFEST.active || state.runs[0]?.id;
        state.baselineRunId = RUNS_MANIFEST.baseline || state.runs[0]?.id;
        return;
      }
      const data = REPORT_DATA || {};
      const id = data?.meta?.scenario_id || "run";
      state.runs = [{ id, label: id, data }];
      state.activeRunId = id;
      state.baselineRunId = id;
    }

    function activeRun() {
      return state.runs.find((run) => run.id === state.activeRunId) || state.runs[0];
    }

    function baselineRun() {
      return state.runs.find((run) => run.id === state.baselineRunId) || state.runs[0];
    }

    function renderHero(run) {
      const hero = document.getElementById("hero");
      hero.innerHTML = "";
      const title = createEl("div", "title", run.data.meta?.scenario_id || "Scenario");
      const meta = createEl("div", "meta");
      const objective = run.data.meta?.objective || "-";
      const status = run.data.meta?.status || "-";
      const generated = run.data.meta?.generated_at || "-";
      const pills = [
        `Objective: ${objective}`,
        `Status: ${status}`,
        `Generated: ${generated}`,
      ];
      pills.forEach((text) => meta.appendChild(createEl("span", "pill", text)));
      hero.appendChild(createEl("div", "muted", "Capacity Desk Report"));
      hero.appendChild(title);
      hero.appendChild(meta);
    }

    const components = {
      RunSelector: (props) => {
        if (state.runs.length <= 1) return null;
        const wrapper = createEl("div", "card");
        const row = createEl("div", "control-row");

        const runSelect = createEl("select");
        state.runs.forEach((run) => {
          const opt = createEl("option");
          opt.value = run.id;
          opt.textContent = `Active: ${run.label}`;
          if (run.id === state.activeRunId) opt.selected = true;
          runSelect.appendChild(opt);
        });
        runSelect.addEventListener("change", (evt) => {
          state.activeRunId = evt.target.value;
          render();
        });

        const baselineSelect = createEl("select");
        state.runs.forEach((run) => {
          const opt = createEl("option");
          opt.value = run.id;
          opt.textContent = `Baseline: ${run.label}`;
          if (run.id === state.baselineRunId) opt.selected = true;
          baselineSelect.appendChild(opt);
        });
        baselineSelect.addEventListener("change", (evt) => {
          state.baselineRunId = evt.target.value;
          render();
        });

        row.appendChild(runSelect);
        if (props.showBaseline) row.appendChild(baselineSelect);
        wrapper.appendChild(row);
        return wrapper;
      },
      KpiGrid: (props) => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const grid = createEl("div", "kpi-grid");
        props.items.forEach((item) => {
          const value = getPath(run.data, item.path);
          const card = createEl("div", "kpi");
          card.appendChild(createEl("div", "label", item.label));
          card.appendChild(createEl("div", "value", item.format === "compact" ? fmtCompact(value) : value ?? "-"));
          card.appendChild(createEl("div", "unit", item.unit));
          grid.appendChild(card);
        });
        wrapper.appendChild(grid);
        return wrapper;
      },
      RunComparisonTable: () => {
        if (state.runs.length <= 1) return null;
        const wrapper = createEl("div", "card");
        wrapper.appendChild(createEl("div", "card-title", "Run Comparison"));
        const table = createEl("table", "table");
        const headers = ["Run", "Total Ship", "End Backlog", "Objective", "Revenue"];
        const thead = createEl("thead");
        const headRow = createEl("tr");
        headers.forEach((h) => headRow.appendChild(createEl("th", null, h)));
        thead.appendChild(headRow);
        table.appendChild(thead);
        const tbody = createEl("tbody");
        state.runs.forEach((run) => {
          const row = createEl("tr");
          const data = run.data;
          row.appendChild(createEl("td", null, run.label));
          row.appendChild(createEl("td", null, fmtCompact(data.derived?.total_ship)));
          row.appendChild(createEl("td", null, fmtCompact(data.derived?.end_backlog)));
          row.appendChild(createEl("td", null, fmtCompact(data.objective?.total)));
          row.appendChild(createEl("td", null, fmtCompact(data.financials?.total_revenue)));
          tbody.appendChild(row);
        });
        table.appendChild(tbody);
        wrapper.appendChild(table);
        return wrapper;
      },
      TimeSeries: (props) => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const chart = createEl("div", "chart");
        wrapper.appendChild(createEl("div", "card-title", props.title || "Chart"));
        wrapper.appendChild(chart);
        const periods = run.data.periods;
        const colorMap = {
          Demand: "#5aa9e6",
          Ship: "#ffb000",
          Backlog: "#e0453a",
        };
        const traces = props.series.map((series, idx) => {
          const y = getPath(run.data, series.path) || [];
          if (series.kind === "bar") {
            return {
              x: periods,
              y,
              name: series.label,
              type: "bar",
              yaxis: series.yaxis || "y",
              opacity: 0.35,
              marker: { color: colorMap[series.label] || PALETTE[idx % PALETTE.length] },
            };
          }
          return {
            x: periods,
            y,
            name: series.label,
            type: "scatter",
            mode: "lines+markers",
            yaxis: series.yaxis || "y",
            line: { color: colorMap[series.label] || PALETTE[idx % PALETTE.length] },
          };
        });
        Plotly.newPlot(chart, traces, {
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: { color: "#e4e7eb", size: 11 },
          legend: { orientation: "h", x: 0, y: 1.12, font: { size: 10 } },
          hovermode: "x unified",
          xaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
          yaxis: { title: props.yaxis || "" , gridcolor: "rgba(255,255,255,0.08)", automargin: true },
          yaxis2: props.yaxis2 ? { title: props.yaxis2, overlaying: "y", side: "right", gridcolor: "rgba(255,255,255,0.04)" } : undefined,
          margin: { t: 48, l: 40, r: 50, b: 40 },
        }, PLOTLY_CONFIG);
        return wrapper;
      },
      ResourceTimeseries: (props) => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const chart = createEl("div", "chart");
        const controlRow = createEl("div", "control-row");
        const resourcesAll = Object.keys(getPath(run.data, props.capacityPath) || {});
        const resourceKinds = run.data.inputs?.resources || {};
        const resources = resourcesAll.filter((rid) => {
          const kind = resourceKinds[rid]?.kind;
          return kind === "component" || kind === "constraint";
        });
        const selectionKey = props.capacityPath || "capacity";
        if (!state.resourceSelection[selectionKey]) {
          state.resourceSelection[selectionKey] = resources.slice(0, 4);
        }
        let selected = state.resourceSelection[selectionKey];

        const filter = createEl("div", "resource-filter");
        resources.forEach((rid) => {
          const label = createEl("label", "resource-chip");
          const checkbox = document.createElement("input");
          checkbox.type = "checkbox";
          checkbox.checked = selected.includes(rid);
          checkbox.addEventListener("change", () => {
            const next = resources.filter((item) => {
              const el = filter.querySelector(`input[data-resource='${item}']`);
              return el && el.checked;
            });
            state.resourceSelection[selectionKey] = next.length ? next : selected;
            render();
          });
          checkbox.setAttribute("data-resource", rid);
          label.appendChild(checkbox);
          label.appendChild(createEl("span", null, rid));
          filter.appendChild(label);
        });

        wrapper.appendChild(createEl("div", "card-title", props.title || "Capacity vs Usage"));
        controlRow.appendChild(filter);
        wrapper.appendChild(controlRow);
        wrapper.appendChild(chart);

        const periods = run.data.periods;
        const capacities = getPath(run.data, props.capacityPath) || {};
        const usage = getPath(run.data, props.usagePath) || {};
        const traces = [];
        selected.forEach((rid, idx) => {
          const color = PALETTE[idx % PALETTE.length];
          traces.push({
            x: periods,
            y: capacities[rid] || [],
            name: `${rid} Capacity`,
            type: "scatter",
            mode: "lines",
            line: { dash: "dash", color },
          });
          traces.push({
            x: periods,
            y: usage[rid] || [],
            name: `${rid} Usage`,
            type: "scatter",
            mode: "lines+markers",
            line: { color },
            marker: { color },
          });
        });
        Plotly.newPlot(chart, traces, {
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: { color: "#e4e7eb", size: 11 },
          legend: { orientation: "h", x: 0, y: 1.12, font: { size: 10 } },
          hovermode: "x unified",
          xaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
          yaxis: { title: props.yaxis || "" , gridcolor: "rgba(255,255,255,0.08)", automargin: true },
          margin: { t: 48, l: 40, r: 50, b: 40 },
        }, PLOTLY_CONFIG);
        return wrapper;
      },
      ResourceUtilization: (props) => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const chart = createEl("div", "chart");
        wrapper.appendChild(createEl("div", "card-title", props.title || "Utilization"));
        wrapper.appendChild(chart);
        const periods = run.data.periods;
        const utilizationAll = getPath(run.data, props.utilizationPath) || {};
        const resourceKinds = run.data.inputs?.resources || {};
        const utilization = Object.keys(utilizationAll).filter((rid) => {
          const kind = resourceKinds[rid]?.kind;
          return kind === "component" || kind === "constraint";
        });
        const traces = utilization.map((rid, idx) => ({
          x: periods,
          y: utilizationAll[rid] || [],
          name: rid,
          type: "scatter",
          mode: "lines+markers",
          line: { color: PALETTE[idx % PALETTE.length] },
          marker: { color: PALETTE[idx % PALETTE.length] },
        }));
        Plotly.newPlot(chart, traces, {
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: { color: "#e4e7eb", size: 11 },
          legend: { orientation: "h", x: 0, y: 1.12, font: { size: 10 } },
          hovermode: "x unified",
          xaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
          yaxis: { title: props.yaxis || "" , gridcolor: "rgba(255,255,255,0.08)", range: [0, 1.2], automargin: true },
          margin: { t: 48, l: 40, r: 50, b: 40 },
        }, PLOTLY_CONFIG);
        return wrapper;
      },
      Heatmap: (props) => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const chart = createEl("div", "chart");
        wrapper.appendChild(createEl("div", "card-title", props.title || "Heatmap"));
        wrapper.appendChild(chart);
        const periods = run.data.periods;
        const data = getPath(run.data, props.path) || {};
        const resourceKinds = run.data.inputs?.resources || {};
        const resources = Object.keys(data).filter((rid) => {
          const kind = resourceKinds[rid]?.kind;
          return kind === "component" || kind === "constraint";
        });
        const z = resources.map((rid) => (data[rid] || []).map((v) => v ?? 0));
        Plotly.newPlot(chart, [{
          z,
          x: periods,
          y: resources,
          type: "heatmap",
          colorscale: [[0, "#2a2f36"], [0.6, "#5aa9e6"], [1, "#ffb000"]],
          zmin: 0,
          zmax: 1,
          colorbar: { thickness: 12, len: 0.8, tickfont: { color: "#e4e7eb", size: 10 } },
        }], {
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: { color: "#e4e7eb", size: 11 },
          hovermode: "closest",
          xaxis: { automargin: true, tickangle: -35 },
          yaxis: { automargin: true },
          margin: { t: 48, l: 90, r: 50, b: 60 },
        }, PLOTLY_CONFIG);
        return wrapper;
      },
      ObjectiveBreakdown: () => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        const obj = run.data.objective || {};
        wrapper.appendChild(createEl("div", "card-title", "Objective Breakdown"));
        const meta = createEl("div", "card-subtitle", `Objective: ${obj.name || "-"}`);
        wrapper.appendChild(meta);
        if (obj.definition) {
          const def = createEl("div", "definition mono", obj.definition);
          wrapper.appendChild(def);
        }
        const chart = createEl("div", "chart");
        wrapper.appendChild(chart);
        if (obj.components) {
          const bars = obj.components.filter((component) => component.label !== "Net");
          const net = obj.components.find((component) => component.label === "Net");
          const traces = bars.map((component, idx) => ({
            x: run.data.periods,
            y: component.series,
            name: component.label,
            type: "bar",
            marker: { color: PALETTE[idx % PALETTE.length] },
          }));
          if (net) {
            traces.push({
              x: run.data.periods,
              y: net.series,
              name: "Net",
              type: "scatter",
              mode: "lines+markers",
              yaxis: "y2",
              line: { color: "#ffb000" },
            });
          }
          Plotly.newPlot(chart, traces, {
            barmode: "stack",
            paper_bgcolor: "rgba(0,0,0,0)",
            plot_bgcolor: "rgba(0,0,0,0)",
            font: { color: "#e4e7eb", size: 11 },
            legend: { orientation: "h", x: 0, y: 1.12, font: { size: 10 } },
            hovermode: "x unified",
            xaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
            yaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
            yaxis2: net ? { overlaying: "y", side: "right", gridcolor: "rgba(255,255,255,0.04)" } : undefined,
            margin: { t: 48, l: 40, r: 50, b: 40 },
          }, PLOTLY_CONFIG);
        } else {
          Plotly.newPlot(chart, [{
            x: run.data.periods,
            y: obj.by_period || [],
            type: "scatter",
            mode: "lines+markers",
            name: "Objective",
          }], {
            paper_bgcolor: "rgba(0,0,0,0)",
            plot_bgcolor: "rgba(0,0,0,0)",
            font: { color: "#e4e7eb", size: 11 },
            hovermode: "x unified",
            xaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
            yaxis: { gridcolor: "rgba(255,255,255,0.08)", automargin: true },
            margin: { t: 48, l: 40, r: 50, b: 40 },
          }, PLOTLY_CONFIG);
        }
        return wrapper;
      },
      ConstraintTable: () => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        wrapper.appendChild(createEl("div", "card-title", "Constraint Inspection"));
        const tableHolder = createEl("div");
        wrapper.appendChild(tableHolder);
        const tableData = run.data.constraints || [];
        new Tabulator(tableHolder, {
          data: tableData,
          layout: "fitColumns",
          height: "360px",
          columns: [
            { title: "Resource", field: "resource" },
            { title: "Kind", field: "kind" },
            { title: "Period", field: "period" },
            { title: "LHS", field: "lhs", formatter: (cell) => fmtFloat(cell.getValue()) },
            { title: "RHS", field: "rhs", formatter: (cell) => fmtFloat(cell.getValue()) },
            { title: "Slack", field: "slack", formatter: (cell) => fmtFloat(cell.getValue()) },
            { title: "Utilization", field: "utilization", formatter: (cell) => {
              const val = cell.getValue();
              return val === null || val === undefined ? "-" : val.toFixed(2);
            }},
          ],
        });
        return wrapper;
      },
      OptionTimeline: () => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        wrapper.appendChild(createEl("div", "card-title", "Selected Options"));
        const selected = run.data.outputs?.selected_options || {};
        const options = Object.keys(selected);
        if (!options.length) {
          wrapper.appendChild(createEl("div", "muted", "No options selected"));
          return wrapper;
        }
        options.forEach((opt) => {
          const start = selected[opt] || "-";
          wrapper.appendChild(createEl("span", "tag", `${opt} · ${start}`));
        });
        return wrapper;
      },
      ContractPanel: () => {
        const run = activeRun();
        const wrapper = createEl("div", "card");
        wrapper.appendChild(createEl("div", "card-title", "Contract Performance"));
        const table = createEl("table", "table");
        const thead = createEl("thead");
        const headRow = createEl("tr");
        ["Contract", "Accepted", "Total Ship", "End Backlog"].forEach((h) => headRow.appendChild(createEl("th", null, h)));
        thead.appendChild(headRow);
        table.appendChild(thead);
        const tbody = createEl("tbody");
        const shipByContract = run.data.outputs?.ship_by_contract || {};
        const backlogByContract = run.data.outputs?.backlog_by_contract || {};
        const accepted = run.data.outputs?.accepted_contracts || {};
        Object.keys(shipByContract).forEach((cid) => {
          const row = createEl("tr");
          row.appendChild(createEl("td", null, cid));
          row.appendChild(createEl("td", null, accepted[cid] ? "Yes" : "No"));
          row.appendChild(createEl("td", null, fmtCompact(_sum(shipByContract[cid] || []))));
          const backlogSeries = backlogByContract[cid] || [];
          row.appendChild(createEl("td", null, fmtCompact(backlogSeries[backlogSeries.length - 1] || 0)));
          tbody.appendChild(row);
        });
        table.appendChild(tbody);
        wrapper.appendChild(table);
        return wrapper;
      },
      BottleneckRunHeatmap: () => {
        if (state.runs.length <= 1) return null;
        const wrapper = createEl("div", "card");
        wrapper.appendChild(createEl("div", "card-title", "Bottleneck Distribution (Runs)"));
        const chart = createEl("div", "chart");
        wrapper.appendChild(chart);
        const resources = new Set();
        state.runs.forEach((run) => {
          Object.keys(run.data.derived?.bottleneck_counts || {}).forEach((r) => resources.add(r));
        });
        const resourceList = Array.from(resources);
        const z = resourceList.map((rid) => {
          return state.runs.map((run) => run.data.derived?.bottleneck_counts?.[rid] || 0);
        });
        Plotly.newPlot(chart, [{
          z,
          x: state.runs.map((run) => run.label),
          y: resourceList,
          type: "heatmap",
          colorscale: [[0, "#2a2f36"], [0.6, "#5aa9e6"], [1, "#ffb000"]],
          zmin: 0,
          colorbar: { thickness: 12, len: 0.8, tickfont: { color: "#e4e7eb", size: 10 } },
        }], {
          paper_bgcolor: "rgba(0,0,0,0)",
          plot_bgcolor: "rgba(0,0,0,0)",
          font: { color: "#e4e7eb", size: 11 },
          hovermode: "closest",
          xaxis: { automargin: true, tickangle: -30 },
          yaxis: { automargin: true },
          margin: { t: 48, l: 90, r: 50, b: 60 },
        }, PLOTLY_CONFIG);
        return wrapper;
      },
    };

    function _sum(values) {
      return values.reduce((acc, v) => acc + Number(v || 0), 0);
    }

    function renderSection(section, container) {
      const sectionEl = createEl("section");
      if (section.title) {
        sectionEl.appendChild(createEl("div", "section-title", section.title));
      }
      const grid = createEl("div", "grid");
      section.blocks.forEach((block) => {
        const component = components[block.type];
        if (!component) return;
        const el = component(block.props || {});
        if (el) {
          const span = block.span || (block.type === "Heatmap" ? 2 : null);
          if (span) {
            el.classList.add(`span-${span}`);
          }
          grid.appendChild(el);
        }
      });
      if (grid.childElementCount) {
        sectionEl.appendChild(grid);
      }
      container.appendChild(sectionEl);
    }

    function render() {
      const run = activeRun();
      renderHero(run);
      const app = document.getElementById("app");
      app.innerHTML = "";
      state.view.sections.forEach((section) => renderSection(section, app));
    }

    function boot() {
      loadRuns();
      state.view = REPORT_VIEW;
      render();
    }

    boot();
  </script>
</body>
</html>
"""
    def _safe_json(value: Any) -> str:
        payload = json.dumps(value)
        return payload.replace("</", "<\\/")

    html = (
        html.replace("__TITLE__", title)
        .replace("__REPORT_DATA_JSON__", _safe_json(report_data))
        .replace("__REPORT_VIEW_JSON__", _safe_json(view_spec))
        .replace(
            "__REPORT_RUNS_JSON__",
            _safe_json(runs_manifest) if runs_manifest is not None else "null",
        )
    )
    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write(html)
