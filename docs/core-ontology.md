# Core Ontology

This document summarizes the core domain model for the Regulus terminal MILP scaffolding.

**Entities**
- `Book`: The base model definition containing `periods`, `assumptions`, `resources`, `bom`, `demand`, `options`, and default `objective`.
- `Scenario`: A lightweight override that applies `ops` (patch operations) and can replace the `objective`.
- `Period`: An ordered time bucket (e.g., monthly). All time-series fields align to this horizon.
- `Resource`: A capacity or budget tracked by period. Fields: `kind` (`component`, `constraint`, `budget`, `stock`), `availability`, optional `unit_cost`.
- `BOM`: Bill of materials for the base SKU. Maps component resource IDs to per-unit usage.
- `DemandContract`: A contract with `units` per period and optional `unit_revenue`, `late_penalty`, `resource_multipliers`, `priority_weight`, and `selectable`.
- `Option`: A discrete decision with `earliest_start`, `latest_start`, optional `exclusive_group`, optional `requires`, and per-resource `deltas` over time. Options can be `enabled` or `must_select`.
- `PatchOp`: A scenario mutation with `op` (`replace` or `shift`), `path`, and `value`.
- `Objective`: One of `max_ship`, `min_cum_backlog`, or `max_revenue`.

**Relationships**
- `periods` defines the horizon; all `availability`, `unit_cost`, `units`, `unit_revenue`, and `late_penalty` series must match its length.
- `bom.components` references resource IDs; all components must exist in `resources`.
- `demand` drives shipments; resource usage is derived from `bom` and `resource_multipliers`.
- `options.deltas` reference resource IDs and shift capacities or budgets relative to the option start period.
- `scenario.ops` apply patches to the `book` before validation and solving.

**Behavioral Assumptions**
- Production equals shipments (no inventory).
- Component and constraint resources are consumed per unit via the BOM and contract multipliers.
- Budget resources must stay nonnegative each period.
- Stock resources must stay nonnegative in cumulative balance across periods.
- Options can start at most once, within their start window.
- Exclusive groups allow at most one option to start.
- `requires` enforces prerequisite option timing.
- If a contract is `selectable`, demand only applies if the solver accepts it.

**Objectives**
- `max_ship`: Maximize weighted shipments.
- `min_cum_backlog`: Minimize weighted backlog over time.
- `max_revenue`: Maximize revenue minus late penalties and component costs when provided.

**Outputs**
- `instance.json`: Fully expanded inputs, assumptions, and objective definition.
- `results.json`: Ship/backlog by contract, selected options, effective capacities, revenue, penalties.
- `summary.json`: Derived metrics, including bottlenecks and utilization.
- `report.html`: Visual summary for executives.
