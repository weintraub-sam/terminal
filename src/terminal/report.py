from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import plotly.graph_objects as go
from plotly.subplots import make_subplots

PLOT_FONT = '"Space Grotesk", "IBM Plex Sans", "Segoe UI", sans-serif'
RESOURCE_PALETTE = ["#0ea5e9", "#f59e0b", "#10b981", "#ef4444", "#14b8a6", "#3b82f6"]
GRID_COLOR = "#e2e8f0"
PLOTLY_CONFIG = {
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": ["lasso2d", "select2d"],
}


def _format_float(value: Optional[float]) -> str:
    if value is None:
        return "-"
    return f"{value:,.2f}"


def _format_compact(value: Optional[float]) -> str:
    if value is None:
        return "-"
    abs_val = abs(value)
    if abs_val >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B"
    if abs_val >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if abs_val >= 1_000:
        return f"{value / 1_000:.1f}k"
    return f"{value:,.0f}"


def _format_datetime(value: Optional[str]) -> str:
    if not value:
        return "-"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime(
            "%b %d, %Y %H:%M"
        )
    except ValueError:
        return value


def _apply_figure_style(fig: go.Figure, title: str, yaxis_title: str) -> None:
    fig.update_layout(
        title=title,
        font=dict(family=PLOT_FONT, size=12, color="#0f172a"),
        margin=dict(l=40, r=20, t=60, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        height=360,
    )
    fig.update_xaxes(showgrid=True, gridcolor=GRID_COLOR, zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor=GRID_COLOR, zeroline=False, title=yaxis_title)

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


def compute_resource_usage(
    instance: Dict[str, Any],
    results: Dict[str, Any],
) -> Dict[str, List[float]]:
    quarters = results.get("quarters") or instance["quarters"]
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
        for t in range(len(quarters)):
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


def compute_metrics(instance: Dict[str, Any], results: Dict[str, Any]) -> Dict[str, Any]:
    quarters = results.get("quarters") or instance["quarters"]
    ship = results.get("ship", [])
    backlog = results.get("backlog", [])
    demand = results.get("total_demand", [])

    capacities = results.get("effective_capacities", {})
    usage = compute_resource_usage(instance, results)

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

    bottleneck_by_quarter = []
    for idx, quarter in enumerate(quarters):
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
            bottleneck_by_quarter.append(
                {
                    "quarter": quarter,
                    "resource": min_resource,
                    "slack": min_slack,
                    "utilization": min_util,
                }
            )

    bottleneck_counts: Dict[str, int] = {}
    for entry in bottleneck_by_quarter:
        resource = entry["resource"]
        bottleneck_counts[resource] = bottleneck_counts.get(resource, 0) + 1
    primary_bottleneck = None
    if bottleneck_counts:
        primary_bottleneck = max(bottleneck_counts.items(), key=lambda item: item[1])[0]

    selected_options = results.get("selected_options", {}) or {}
    selected_only = {key: value for key, value in selected_options.items() if value}
    manifest = instance.get("manifest", {}) or {}

    metrics = {
        "quarters": quarters,
        "ship": ship,
        "backlog": backlog,
        "total_demand": demand,
        "objective": results.get("objective_name"),
        "objective_value": results.get("objective"),
        "total_ship": _series_sum(ship),
        "end_backlog": backlog[-1] if backlog else 0.0,
        "selected_options": selected_only,
        "selected_options_all": selected_options,
        "resource_usage": usage,
        "resource_capacity": capacities,
        "resource_utilization": utilization,
        "resource_slack": slack,
        "bottleneck_by_quarter": bottleneck_by_quarter,
        "bottleneck_counts": bottleneck_counts,
        "primary_bottleneck": primary_bottleneck,
        "total_revenue": results.get("total_revenue"),
        "total_penalty": results.get("total_penalty"),
        "status": results.get("status"),
        "scenario_id": instance.get("scenario_id") or manifest.get("scenario_id"),
        "generated_at": manifest.get("generated_at"),
        "objective_definition": manifest.get("objective_definition"),
    }
    return metrics


def _render_table(headers: List[str], rows: List[List[str]]) -> str:
    header_cells = "".join(f"<th>{cell}</th>" for cell in headers)
    row_html = []
    for row in rows:
        row_cells = "".join(f"<td>{cell}</td>" for cell in row)
        row_html.append(f"<tr>{row_cells}</tr>")
    body = "".join(row_html)
    return f"<table><thead><tr>{header_cells}</tr></thead><tbody>{body}</tbody></table>"


def _figure_shipments(metrics: Dict[str, Any]) -> go.Figure:
    quarters = metrics["quarters"]
    ship = metrics["ship"]
    demand = metrics["total_demand"]
    backlog = metrics["backlog"]

    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=quarters,
            y=demand,
            name="Demand",
            mode="lines+markers",
            line=dict(color="#0ea5e9", width=3),
            marker=dict(size=6),
            hovertemplate="Quarter %{x}<br>Demand %{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=quarters,
            y=ship,
            name="Ship",
            mode="lines+markers",
            line=dict(color="#22c55e", width=3),
            marker=dict(size=6),
            hovertemplate="Quarter %{x}<br>Ship %{y:,.0f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            x=quarters,
            y=backlog,
            name="Backlog",
            opacity=0.35,
            marker=dict(color="#f59e0b"),
            hovertemplate="Quarter %{x}<br>Backlog %{y:,.0f}<extra></extra>",
        ),
        secondary_y=True,
    )
    _apply_figure_style(fig, "Demand vs Shipments (Backlog on Secondary Axis)", "Units")
    fig.update_yaxes(title_text="Backlog", secondary_y=True, gridcolor="rgba(0,0,0,0)")
    return fig


def _figure_capacity(metrics: Dict[str, Any]) -> go.Figure:
    quarters = metrics["quarters"]
    usage = metrics["resource_usage"]
    capacities = metrics["resource_capacity"]

    fig = go.Figure()
    resource_ids = sorted(usage.keys())
    for idx, resource_id in enumerate(resource_ids):
        series = usage[resource_id]
        cap_series = capacities.get(resource_id)
        if not cap_series:
            continue
        color = RESOURCE_PALETTE[idx % len(RESOURCE_PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=quarters,
                y=cap_series,
                name=f"{resource_id} Capacity",
                mode="lines",
                line=dict(color=color, width=2, dash="dash"),
                hovertemplate="Quarter %{x}<br>Capacity %{y:,.0f}<extra></extra>",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=quarters,
                y=series,
                name=f"{resource_id} Usage",
                mode="lines+markers",
                line=dict(color=color, width=3),
                marker=dict(size=6),
                hovertemplate="Quarter %{x}<br>Usage %{y:,.0f}<extra></extra>",
            )
        )
    _apply_figure_style(fig, "Component/Constraint Capacity vs Usage", "Units")
    return fig


def _figure_utilization(metrics: Dict[str, Any]) -> go.Figure:
    quarters = metrics["quarters"]
    utilization = metrics["resource_utilization"]
    fig = go.Figure()
    resource_ids = sorted(utilization.keys())
    for idx, resource_id in enumerate(resource_ids):
        series = utilization[resource_id]
        color = RESOURCE_PALETTE[idx % len(RESOURCE_PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=quarters,
                y=series,
                name=f"{resource_id} Utilization",
                mode="lines+markers",
                line=dict(color=color, width=3),
                marker=dict(size=6),
                hovertemplate="Quarter %{x}<br>Utilization %{y:.2f}<extra></extra>",
            )
        )
    fig.add_hline(
        y=1,
        line_color="#ef4444",
        line_dash="dot",
        annotation_text="Full capacity",
        annotation_position="top left",
        annotation_font_color="#ef4444",
    )
    _apply_figure_style(fig, "Resource Utilization", "Usage / Capacity")
    fig.update_yaxes(range=[0, 1.2])
    return fig


def _figure_heatmap(metrics: Dict[str, Any]) -> go.Figure:
    quarters = metrics["quarters"]
    utilization = metrics["resource_utilization"]
    if not utilization:
        return go.Figure()

    def _avg(series: List[Optional[float]]) -> float:
        values = [value for value in series if value is not None]
        return sum(values) / len(values) if values else 0.0

    resource_ids = sorted(utilization.keys(), key=lambda rid: _avg(utilization[rid]), reverse=True)
    z = []
    for resource_id in resource_ids:
        series = utilization[resource_id]
        z.append([(value if value is not None else 0.0) for value in series])

    fig = go.Figure(
        data=[
            go.Heatmap(
                z=z,
                x=quarters,
                y=resource_ids,
                colorscale=[
                    [0.0, "#e2e8f0"],
                    [0.6, "#7dd3fc"],
                    [1.0, "#f97316"],
                ],
                zmin=0,
                zmax=1,
                hovertemplate="Resource %{y}<br>Quarter %{x}<br>Utilization %{z:.2f}<extra></extra>",
            )
        ]
    )
    _apply_figure_style(fig, "Constraint Utilization Heatmap", "Utilization")
    fig.update_yaxes(title_text="")
    return fig


def write_report_html(
    metrics: Dict[str, Any],
    output_path: str,
    title: str = "Scenario Report",
) -> None:
    scenario_id = metrics.get("scenario_id") or title
    generated_at = _format_datetime(metrics.get("generated_at"))
    objective = metrics.get("objective") or "-"
    objective_definition = metrics.get("objective_definition") or "-"
    status = metrics.get("status") or "-"

    summary_rows = [
        ["Objective", str(objective)],
        ["Objective Value", _format_float(metrics.get("objective_value"))],
        ["Total Ship", _format_float(metrics.get("total_ship"))],
        ["End Backlog", _format_float(metrics.get("end_backlog"))],
        ["Total Revenue", _format_float(metrics.get("total_revenue"))],
        ["Total Penalty", _format_float(metrics.get("total_penalty"))],
        ["Solver Status", status],
    ]

    option_rows = [
        [option_id, str(start)]
        for option_id, start in metrics.get("selected_options", {}).items()
    ]
    if not option_rows:
        option_rows = [["-", "-"]]

    bottleneck_rows = [
        [
            entry["quarter"],
            entry["resource"],
            _format_float(entry["slack"]),
            _format_float(entry.get("utilization")),
        ]
        for entry in metrics.get("bottleneck_by_quarter", [])
    ]
    if not bottleneck_rows:
        bottleneck_rows = [["-", "-", "-", "-"]]

    summary_table = _render_table(["Metric", "Value"], summary_rows)
    options_table = _render_table(["Option", "Start Quarter"], option_rows)
    bottleneck_table = _render_table(
        ["Quarter", "Resource", "Slack", "Utilization"], bottleneck_rows
    )

    selected_options = metrics.get("selected_options", {})
    if selected_options:
        options_chips = "".join(
            f"<span class='chip'>{option_id} · {start}</span>"
            for option_id, start in selected_options.items()
        )
    else:
        options_chips = "<span class='muted'>No options selected</span>"

    bottleneck_counts = metrics.get("bottleneck_counts", {}) or {}
    total_quarters = len(metrics.get("quarters") or [])
    if bottleneck_counts:
        bottleneck_summary_rows = []
        for resource_id, count in sorted(
            bottleneck_counts.items(), key=lambda item: item[1], reverse=True
        ):
            bottleneck_summary_rows.append(
                f"<div class='stat-row'><span>{resource_id}</span>"
                f"<span>{count}/{total_quarters} quarters</span></div>"
            )
        bottleneck_summary_html = "".join(bottleneck_summary_rows)
    else:
        bottleneck_summary_html = "<span class='muted'>No binding constraints detected</span>"

    primary_bottleneck = metrics.get("primary_bottleneck")
    primary_bottleneck_label = (
        f"{primary_bottleneck} ({bottleneck_counts.get(primary_bottleneck, 0)}/{total_quarters})"
        if primary_bottleneck
        else "-"
    )

    fig_ship = _figure_shipments(metrics)
    fig_capacity = _figure_capacity(metrics)
    fig_util = _figure_utilization(metrics)
    fig_heat = _figure_heatmap(metrics)

    kpi_cards = [
        ("Total Ship", _format_compact(metrics.get("total_ship")), "units"),
        ("End Backlog", _format_compact(metrics.get("end_backlog")), "units"),
        ("Total Revenue", _format_compact(metrics.get("total_revenue")), "value"),
        ("Objective Value", _format_compact(metrics.get("objective_value")), objective),
        ("Primary Bottleneck", primary_bottleneck_label, "quarters"),
    ]
    kpi_html = "".join(
        "<div class='kpi-card'>"
        f"<div class='kpi-label'>{label}</div>"
        f"<div class='kpi-value'>{value}</div>"
        f"<div class='kpi-sub'>{sub}</div>"
        "</div>"
        for label, value, sub in kpi_cards
    )

    objective_definition_html = (
        f"<div class='muted'>Objective Definition: <code>{objective_definition}</code></div>"
        if objective_definition != "-"
        else ""
    )

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
  <style>
    @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=IBM+Plex+Sans:wght@400;500&display=swap');
    :root {{
      --ink: #0f172a;
      --muted: #475569;
      --card: #ffffff;
      --border: #e2e8f0;
      --accent: #0ea5e9;
      --accent-2: #f59e0b;
      --shadow: 0 18px 45px rgba(15, 23, 42, 0.12);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: {PLOT_FONT};
      color: var(--ink);
      background:
        radial-gradient(circle at top right, rgba(14, 165, 233, 0.12), transparent 45%),
        radial-gradient(circle at 20% 10%, rgba(245, 158, 11, 0.15), transparent 40%),
        #f8fafc;
    }}
    .container {{
      max-width: 1200px;
      margin: 32px auto 60px;
      padding: 0 24px;
    }}
    .hero {{
      background: var(--card);
      border-radius: 24px;
      padding: 28px;
      border: 1px solid var(--border);
      box-shadow: var(--shadow);
    }}
    .eyebrow {{
      text-transform: uppercase;
      font-size: 12px;
      letter-spacing: 0.2em;
      color: var(--muted);
      font-weight: 600;
    }}
    h1 {{
      margin: 10px 0 6px;
      font-size: 32px;
    }}
    .meta {{
      color: var(--muted);
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      font-size: 14px;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      background: rgba(15, 23, 42, 0.06);
      font-size: 12px;
      font-weight: 600;
      color: var(--ink);
    }}
    .kpi-grid {{
      margin-top: 18px;
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
    }}
    .kpi-card {{
      background: #f8fafc;
      border-radius: 16px;
      padding: 14px 16px;
      border: 1px solid var(--border);
    }}
    .kpi-label {{
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--muted);
      font-weight: 600;
    }}
    .kpi-value {{
      font-size: 24px;
      font-weight: 600;
      margin-top: 6px;
    }}
    .kpi-sub {{
      font-size: 12px;
      color: var(--muted);
    }}
    .section {{
      margin-top: 28px;
    }}
    .section-title {{
      font-size: 20px;
      font-weight: 600;
      margin-bottom: 12px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 16px;
    }}
    .grid-2 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));
      gap: 16px;
    }}
    .card {{
      background: var(--card);
      border-radius: 18px;
      padding: 18px;
      border: 1px solid var(--border);
      box-shadow: 0 12px 30px rgba(15, 23, 42, 0.08);
    }}
    .chip {{
      display: inline-flex;
      align-items: center;
      padding: 6px 10px;
      border-radius: 999px;
      background: rgba(14, 165, 233, 0.12);
      color: #0369a1;
      font-size: 12px;
      margin: 4px 6px 0 0;
      font-weight: 600;
    }}
    .muted {{
      color: var(--muted);
      font-size: 13px;
    }}
    table {{
      border-collapse: collapse;
      width: 100%;
      font-size: 13px;
    }}
    th, td {{
      padding: 8px 10px;
      text-align: left;
      border-bottom: 1px solid var(--border);
    }}
    th {{
      text-transform: uppercase;
      letter-spacing: 0.08em;
      font-size: 11px;
      color: var(--muted);
    }}
    tr:nth-child(even) {{
      background: #f8fafc;
    }}
    .stat-row {{
      display: flex;
      justify-content: space-between;
      font-size: 13px;
      padding: 6px 0;
      border-bottom: 1px dashed var(--border);
    }}
    .stat-row:last-child {{
      border-bottom: none;
    }}
    .chart {{
      padding: 8px 12px 0;
    }}
    code {{
      background: #f1f5f9;
      padding: 2px 6px;
      border-radius: 6px;
      font-size: 12px;
    }}
  </style>
</head>
<body>
  <div class="container">
    <header class="hero">
      <div class="eyebrow">Scenario Report</div>
      <h1>{scenario_id}</h1>
      <div class="meta">
        <span class="pill">Objective: {objective}</span>
        <span class="pill">Status: {status}</span>
        <span class="pill">Generated: {generated_at}</span>
      </div>
      <div class="kpi-grid">
        {kpi_html}
      </div>
    </header>

    <section class="section">
      <div class="section-title">Decision Context</div>
      <div class="grid">
        <div class="card">
          <h3>Selected Options</h3>
          <div>{options_chips}</div>
          <div style="margin-top: 12px;">{options_table}</div>
        </div>
        <div class="card">
          <h3>Bottleneck Summary</h3>
          <div>{bottleneck_summary_html}</div>
          <div style="margin-top: 12px;">{bottleneck_table}</div>
        </div>
        <div class="card">
          <h3>Summary</h3>
          {objective_definition_html}
          {summary_table}
        </div>
      </div>
    </section>

    <section class="section">
      <div class="section-title">Throughput Story</div>
      <div class="card chart">{fig_ship.to_html(include_plotlyjs="cdn", full_html=False, config=PLOTLY_CONFIG)}</div>
    </section>

    <section class="section">
      <div class="section-title">Capacity & Utilization</div>
      <div class="grid-2">
        <div class="card chart">{fig_capacity.to_html(include_plotlyjs=False, full_html=False, config=PLOTLY_CONFIG)}</div>
        <div class="card chart">{fig_util.to_html(include_plotlyjs=False, full_html=False, config=PLOTLY_CONFIG)}</div>
      </div>
    </section>

    <section class="section">
      <div class="section-title">Constraint Heatmap</div>
      <div class="card chart">{fig_heat.to_html(include_plotlyjs=False, full_html=False, config=PLOTLY_CONFIG)}</div>
    </section>
  </div>
</body>
</html>
"""
    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write(html)


def write_summary_json(metrics: Dict[str, Any], output_path: str) -> None:
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(metrics, handle, indent=2)
