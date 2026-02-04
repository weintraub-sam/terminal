# Design

This repo is intentionally lean. The power is the MILP solver plus a small set of primitives that map to how the business thinks.

**Primitives**
- `periods`: ordered time buckets (monthly, financial-model style).
- `resources`: capacities and budgets (`component`, `constraint`, `budget`, `stock`).
- `bom`: per-unit component usage for the base SKU.
- `demand`: contracts with units (and optional revenue/penalty) per period.
- `options`: discrete choices with start windows and resource deltas.

**Model Behavior**
- Production = shipments (no inventory).
- Components consume resources via BOM and contract multipliers.
- Budgets must be nonnegative each period; stock budgets must be nonnegative cumulatively.
- Options can start at most once and are limited by their start window.
- Exclusive groups allow only one option in a group.

**Scenarios**
Scenarios are just patch lists (`replace`, `shift`) applied to the base book. Keep them small and composable.

**Outputs**
- `instance.json`: compiled inputs + assumptions.
- `results.json`: decisions and flows from the solver.
- `summary.json`: derived bottlenecks and utilization.
- `report.html`: visual summary for executives.
