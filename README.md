# terminal

Lean MILP scaffolding for Regulus capacity scenarios. The only power here is the solver plus a small set of primitives you can assemble quickly.

**Quick Start**

1. `uv sync`
1. `desk validate book/base.yaml`
1. `desk run book/base.yaml --scenario scenarios/carrollton_1w.yaml --report`

**Core Inputs (book.yaml)**

- `assumptions`: list of business assumptions (strings). These are carried into the instance output.
- `objective`: `max_ship`, `min_cum_backlog`, or `max_revenue`.
- `quarters`: ordered periods (e.g., `Q1..Q8`).
- `resources`: capacity constraints. Each resource has `kind` (`component`, `constraint`, `budget`, `stock`) and `availability` by period.
- `resources[*].unit_cost`: optional per-unit cost series (used in `max_revenue`).
- `bom`: per-unit component usage for the base SKU.
- `demand`: contracts. Each contract has `units` by period, optional `unit_revenue`, optional `late_penalty`, optional `resource_multipliers`, optional `selectable`, and optional `downpayment` (resource deltas applied if accepted).
- `options`: capacity ramps. Each option has `earliest_start`, `latest_start`, optional `exclusive_group`, optional `requires`, optional `requires_selected`, optional `enabled`, optional `must_select`, optional `option_cost`, and `deltas` by resource.

**Scenario Inputs (scenario.yaml)**

- `scenario_id`: identifier.
- `objective`: optional override of the book objective.
- `ops`: patch operations (`replace`, `multiply`, `shift`) applied to the book before validation.

**Constraints (Model Assumptions)**

- Production equals shipments (no inventory).
- Component resources are consumed per unit via BOM (plus contract multipliers).
- Constraint resources are consumed per unit via multipliers.
- Budget resources must remain nonnegative after option deltas in each period.
- Stock resources must remain nonnegative in cumulative balance across periods.
- Options start at most once, within their start window.
- Exclusive groups allow at most one start.
- `requires` enforces prerequisite option timing.
- `requires_selected` enforces co-selection (no timing order).
- `option_cost` is an objective penalty applied if the option is selected.
- If a contract is `selectable`, demand and downpayment only apply if the solver accepts it.

**Objectives**

- `max_ship`: maximize weighted shipments.
- `min_cum_backlog`: minimize weighted backlog over time.
- `max_revenue`: maximize revenue minus late penalties and component costs (if provided).

**Outputs**

- `instance.json`: fully expanded inputs, assumptions, and objective definition.
- `results.json`: ship/backlog by contract, selected options, effective capacities, revenue, penalties.
- `report.html`: interactive charts (demand vs ship, capacity vs usage, utilization) plus summary tables.
- `summary.json`: derived metrics including bottlenecks and resource utilization.

**Report**

- `desk run book/base.yaml --report` writes `report.html` and `summary.json` into the run directory.
- `desk report out/base` regenerates `out/base/report.html` and `out/base/summary.json`.

**Mapping to QUESTIONS.md**

- Carrollton/Mesquite timing: patch `options[carrollton_purchase].earliest_start/latest_start`.
- USG contract: add a new contract with `units` and `unit_revenue`.
- Propellant bottleneck: compare `effective_capacities` vs implied usage from `ship_by_contract` + BOM.
- Pretis investment: add option deltas and evaluate backlog clearance by period.
- Competing SKU/price: model as a second contract with different `unit_revenue` and `resource_multipliers`.
- Supplier-specific parts: model separate component resources per supplier and route usage via `resource_multipliers`.
