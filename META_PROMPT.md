You are designing a terminal-first MILP scenario system from first principles.
Use the current repo state as an experiment, not as a constraint.

Goals
- Maximize codex-cli success at creating valid, meaningful scenarios.
- Maximize explainability by exposing all MILP-relevant inputs/outputs as structured components.
- Produce massive amounts of evidence (not prose) that can be explained downstream.
- Keep UI minimal; terminal is the primary interface.
- Primitives/abstractions/components are the highest-priority design surface.
- All MILP inputs must be represented as named components that can be assembled into an instance.

Constraints
- Output should be minimal text; codex-cli will explain evidence.
- Do not require delta-vs-baseline unless baseline is explicitly defined.
- Prefer structures and conventions that reduce ambiguity.
- Design for future visualization: evidence should be componentized (tables/series/graphs).
- Optimize for codex-cli reliability: prefer strict schemas, explicit defaults, tight enums, and minimal degrees of freedom.

Baseline rules
- Baseline must be explicitly named by the user or by a file ID/path.
- If no baseline is specified, do not compute comparisons.
- Provide a clear ergonomic baseline mechanism (e.g., `--baseline out/base`).

Repo context (embed in your design)
- Primitives: `periods`, `resources`, `bom`, `demand`, `options`.
- Resources have `kind`: `component`, `constraint`, `budget`, `stock`.
- Model behavior: production = shipments (no inventory); components consume via BOM and multipliers; budgets nonnegative each period; stock nonnegative cumulatively; options start at most once within window; exclusive groups allow only one; `requires` enforces prerequisites.
- Objectives: `max_ship`, `min_cum_backlog`, `max_revenue`.
- Scenarios are patch lists with `replace`/`shift` ops applied to base book.
- Inputs live in `book/base.yaml`; example scenario in `scenarios/example.yaml`.
- Outputs: `instance.json`, `results.json`, `summary.json`, `report.html`.
- CLI entrypoint is `desk` with `validate`, `compile`, `solve`, `run`, `report`.
- Project uses `uv` for dependency management.
- Existing implementation patterns to evaluate for porting:
  - `instance.json` includes `model_assumptions` and `manifest` with objective definition.
  - `results.json` includes contract-level shipments/backlog, option selection, and effective capacities.
  - `report_data.json` structure: `inputs`, `outputs`, `derived`, `objective`, `financials`, `constraints`.
  - Constraint evidence rows include LHS/RHS/slack/utilization per period.
  - Objective breakdown includes per-period and per-contract contributions.
  - Report view spec encodes visualization blocks (timeseries, heatmap, tables).

QUESTIONS to answer (use as design targets)
- Metal parts from Carrollton timing vs investment/ramp (1 week, 1 month, 6 months).
- Metal parts from Mesquite timing vs investment/ramp (1 week, 1 month, 6 months).
- These two are mutually exclusive short-term.
- Landing a USG contract for XX per month.
- When does propellant become the bottleneck?
- Can we solve existing backlog with a Pretis investment (X investment to achieve Y ramp)?
- Contract tradeoffs: SKU/price/qty using shared equipment.
- What if we get a massive USG grant for a specific project?

Deliverable format (short, no extra text)
- Purpose (one sentence)
- Inputs (structured components + composition rules + required metadata + validation rules)
- Outputs (evidence contracts: full MILP inputs, variable values, constraint rows, objective terms, traceability indices)
- Flow (scenario creation → run → evidence bundle → summary)
- Repo Changes (smallest viable changes; explicitly list what to port from current implementation and why)
