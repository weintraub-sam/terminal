# POC Build Plan: Terminal-First MILP Scenarios + Evidence (1 Afternoon)

> **Goal:** Ship a vertical slice that proves: **AI can assemble valid MILP scenarios** (via patches), **MILP solves them**, and **the output is explainable** via auditable evidence tables — all via terminal.

This plan is aligned to the current ontology: **Book + Scenario(ops) + MILP + Outputs**. 

---

## 0) Acceptance Criteria (the demo must pass)

### One command demo

1. `desk catalog --json -b book/base.yaml`
2. `codex-cli (prompt → scenarios/demo.yaml)` using only catalog + schema rules
3. `desk run -b book/base.yaml -s scenarios/demo.yaml -o out/demo --baseline out/base`
4. Show these files:

   * `out/demo/summary.json` (bottleneck month, chosen options, objective value)
   * `out/demo/evidence/con_rows.jsonl` (binding constraints by period with slack/utilization)
   * `out/demo/evidence/coefficients.jsonl` + `out/demo/evidence/obj_terms.jsonl` (why / why-not explanation support)

### Must support the core “CEO questions”

All are answered by **scenario variants** (patches) over the same base:

* Carrollton vs Mesquite timing (1w/1m/6m approximated in monthly index)
* Mutual exclusivity short-term
* USG contract award XX/month
* When propellant becomes bottleneck
* Pretis investment ramp clearing backlog
* Tradeoffs across contracts/SKUs via shared resources
* Massive USG grant enabling projects

---

## 1) Glossary (so implementation is unambiguous)

These map directly to the ontology. 

* **Book**: base model definition containing `periods`, `assumptions`, `resources`, `bom`, `demand`, `options`, default `objective`. 
* **Scenario**: lightweight override that applies `ops` patches and can replace objective. 
* **PatchOp**: `{ op: replace|shift, path, value }`. 
* **Period**: ordered time buckets (monthly for POC). All series align. 
* **Resource**: capacity/budget tracked by period; `kind ∈ {component,constraint,budget,stock}`; has `availability` (series), optional `unit_cost` (series). 
* **BOM**: maps component resource IDs to per-unit usage. 
* **DemandContract**: contract with `units` per period and optional `unit_revenue`, `late_penalty`, `resource_multipliers`, `priority_weight`, and `selectable`. 
* **Option**: discrete decision with `earliest_start`, `latest_start`, optional `exclusive_group`, optional `requires`, and per-resource `deltas` over time; options can be `enabled` or `must_select`. 
* **Objective**: one of `max_ship | min_cum_backlog | max_revenue`. 

---

## 2) Data Formats (YAML) — stabilize patch paths for codex reliability

### Critical choice: use **maps keyed by IDs**, not lists

This is the #1 codex-cli reliability multiplier: patch paths become stable and non-hallucinatory.

**Paths are JSON-pointer-like** (e.g., `/resources/metal_parts/availability`).

### Book schema (POC)

```yaml
# book/base.yaml
periods: [m01, m02, m03, m04, m05, m06, m07, m08, m09, m10, m11, m12]

assumptions:
  production_equals_shipments: true

resources:
  <resource_id>:
    kind: component|constraint|budget|stock
    availability: [number, ...]         # length == len(periods)
    unit_cost: [number, ...]            # optional, length == len(periods)

bom:
  components:
    <resource_id>: number               # per-unit usage >= 0

demand:
  <contract_id>:
    units: [number, ...]                # length == len(periods)
    unit_revenue: [number, ...]         # optional, length == len(periods)
    late_penalty: [number, ...]         # optional, length == len(periods)
    resource_multipliers:               # optional
      <resource_id>: number             # multiplies BOM usage
    priority_weight: number             # optional, used by max_ship/min backlog weighting
    selectable: bool                    # optional; if true solver decides accept

options:
  <option_id>:
    enabled: bool                       # optional; default true
    must_select: bool                   # optional; default false
    earliest_start: int                 # 0-based period index
    latest_start: int                   # 0-based period index, >= earliest_start
    exclusive_group: string             # optional
    requires: [<option_id>, ...]        # optional prerequisites
    deltas:                             # per-resource delta series applied after option start
      <resource_id>: [number, ...]      # length == len(periods), offset-from-start

objective: max_ship|min_cum_backlog|max_revenue
```

### Scenario schema (POC)

```yaml
# scenarios/demo.yaml
base: book/base.yaml
objective: max_revenue                  # optional override
ops:
  - op: replace
    path: /demand/usg_new/units
    value: [0,0,40,40,40,40,40,40,40,40,40,40]
  - op: replace
    path: /options/metal_carrollton/earliest_start
    value: 0
  - op: shift
    path: /options/metal_carrollton/deltas/metal_parts
    value: 1                            # shift right by 1 offset (delay ramp)
```

---

## 3) Validation Rules (must be strict and machine-readable)

Implement `desk validate --json` returning structured errors (no prose). This enables codex to self-correct.

### Schema validation (JSON Schema)

* Required top-level fields exist
* Enums valid: resource kinds, objective, patch op types

### Semantic validation (custom)

1. `len(series) == len(periods)` for every:

   * resources.*.availability, unit_cost
   * demand.*.units, unit_revenue, late_penalty
   * options.*.deltas.*
     (All series align to horizon. )
2. BOM references existing resource IDs. 
3. Demand resource multipliers reference existing resources
4. Options:

   * `0 <= earliest_start <= latest_start < len(periods)`
   * `deltas` resource IDs exist
   * `requires` option IDs exist
   * `exclusive_group` constraint is satisfiable (not required, but warn if impossible windows)
5. Scenario ops:

   * `op in {replace, shift}` 
   * `path` is in a **whitelist of patchable paths** (provided by `desk catalog`)
   * `replace` value type matches target type
   * `shift` only allowed on list/series targets; `value` must be int; fill=0

---

## 4) CLI Contract (terminal-first, minimal surface area)

### Commands (must exist)

* `desk catalog --json -b book/base.yaml`
* `desk validate --json -b book/base.yaml [-s scenarios/x.yaml]`
* `desk run -b book/base.yaml -s scenarios/x.yaml -o out/run_id [--baseline out/base]`

Keep existing entrypoints if present (`validate`, `compile`, `solve`, `run`, `report`), but the POC only needs the above to be rock-solid.

### `desk catalog --json` output (codex “safe API”)

Must include:

* `objective_enum`: `[max_ship, min_cum_backlog, max_revenue]` 
* `resource_kind_enum`: `[component, constraint, budget, stock]` 
* `op_enum`: `[replace, shift]` 
* `periods`: list + length
* IDs: resources, demand contracts, options, exclusive groups
* **patchable_paths**: explicit list of allowed JSON-pointer paths, such as:

  * `/objective`
  * `/resources/<rid>/availability`
  * `/resources/<rid>/unit_cost`
  * `/demand/<cid>/units`
  * `/demand/<cid>/unit_revenue`
  * `/demand/<cid>/late_penalty`
  * `/demand/<cid>/selectable`
  * `/options/<oid>/enabled`
  * `/options/<oid>/must_select`
  * `/options/<oid>/earliest_start`
  * `/options/<oid>/latest_start`
  * `/options/<oid>/deltas/<rid>`

---

## 5) MILP Model Spec (POC, monthly horizon)

Model behavior must match assumptions. 

### Indices

* Periods `t = 0..T-1` (T=12)
* Contracts `c ∈ demand`
* Options `o ∈ options`
* Resources `r ∈ resources`

### Derived inputs

* Usage per unit: `use[c,r] = bom.components.get(r,0) * demand[c].resource_multipliers.get(r,1)`
* Base availability: `avail0[r,t] = resources[r].availability[t]`
* Option delta offset: `delta[o,r,k] = options[o].deltas.get(r,[0]*T)[k]` for k=0..T-1

### Decision variables

* `ship[c,t] >= 0` continuous
* `backlog[c,t] >= 0` continuous
* `start[o,t] ∈ {0,1}` binary (option starts)
* `accept[c] ∈ {0,1}` binary **only if** demand[c].selectable == true; else fixed to 1

### Option feasibility constraints

* Start window: `start[o,t] = 0` if `t < earliest_start` or `t > latest_start`
* Start at most once: `Σ_t start[o,t] <= 1` 
* If `enabled == false`: `Σ_t start[o,t] == 0`
* If `must_select == true`: `Σ_t start[o,t] == 1`

### Exclusive group constraints

For each group `g`, let `O_g = {o | options[o].exclusive_group == g}`:

* `Σ_{o∈O_g} Σ_t start[o,t] <= 1` 

### Requires constraints

For each option `o` requiring prereq `p`:

* For all `t`: `start[o,t] <= Σ_{s=0..t} start[p,s]` 

### Demand / backlog constraints (no inventory; backlog only)

For each contract `c` and period `t`:

* Let `D[c,t] = demand[c].units[t] * accept[c]` (if not selectable, accept=1)
* Flow:

  * `backlog[c,t] = backlog[c,t-1] + D[c,t] - ship[c,t]` (with `backlog[c,-1] = 0`)
* Feasibility:

  * `ship[c,t] <= backlog[c,t-1] + D[c,t]`

### Effective availability (convolution of option deltas)

For each resource `r` and period `t`:

* `avail[r,t] = avail0[r,t] + Σ_o Σ_{s=0..t} start[o,s] * delta[o,r,t-s]`

### Resource constraints by kind

* If `resources[r].kind in {component, constraint}`:
  `Σ_c ship[c,t] * use[c,r] <= avail[r,t]` 
* If `kind == budget`:
  `avail[r,t] >= 0` for all t 
* If `kind == stock`: cumulative nonnegative
  `Σ_{i=0..t} avail[r,i] - Σ_{i=0..t} Σ_c ship[c,i]*use[c,r] >= 0` 
  (POC can include stock but keep base book minimal if time is tight.)

### Objective (POC default: max_revenue)

Objective is in the ontology. 

For `max_revenue` maximize:

* Revenue: `Σ_{c,t} ship[c,t] * unit_revenue[c,t]`
* Minus late penalties: `Σ_{c,t} backlog[c,t] * late_penalty[c,t]` (if missing, treat as 0)
* Minus component costs (optional):
  `Σ_{r,t} (Σ_c ship[c,t]*use[c,r]) * resources[r].unit_cost[t]` (if unit_cost exists)

---

## 6) Output Bundle + Evidence Contracts (explainability-first)

Ontology-required outputs: `instance.json`, `results.json`, `summary.json`, `report.html`. 
POC adds `evidence/*.jsonl` and optional baseline diffs.

### Output layout

`out/<run_id>/`

* `instance.json` — expanded book+scenario+assumptions+objective 
* `results.json` — ship/backlog by contract, selected options, effective capacities, revenue/penalties 
* `summary.json` — derived metrics including bottlenecks and utilization 
* `report.html` — optional (stub ok for POC) 
* `evidence/`

  * `con_rows.jsonl`
  * `coefficients.jsonl`
  * `obj_terms.jsonl`
  * `var_values.jsonl`
  * `bottlenecks.jsonl`
* If `--baseline` provided:

  * `diff/con_rows.delta.jsonl`
  * `diff/obj_terms.delta.jsonl`
  * `diff/var_values.delta.jsonl`

### Evidence file specs (minimum required columns)

#### `evidence/var_values.jsonl`

One row per variable instance:

```json
{"var":"ship","contract":"backlog_existing","t":3,"value":52.0}
{"var":"start","option":"metal_carrollton","t":0,"value":1}
{"var":"accept","contract":"usg_new","value":1}
```

#### `evidence/con_rows.jsonl`

One row per constraint instance (per period where applicable):

```json
{"family":"capacity","resource":"propellant","t":3,"lhs":160.0,"rhs":120.0,"sense":"<=","slack":-40.0,"utilization":1.3333}
{"family":"budget_nonneg","resource":"cash","t":0,"lhs":0.0,"rhs":0.0,"sense":">=","slack":0.0,"utilization":null}
{"family":"exclusive","group":"metal_short_term","lhs":1.0,"rhs":1.0,"sense":"<=","slack":0.0}
```

#### `evidence/coefficients.jsonl`

Coefficient-level trace: (constraint, variable, coefficient, source pointers)

```json
{"con_family":"capacity","con_key":{"resource":"propellant","t":3},"var":"ship","var_key":{"contract":"usg_new","t":3},"coef":2.0,"source":"bom.components[propellant] * demand.usg_new.resource_multipliers[propellant]"}
```

#### `evidence/obj_terms.jsonl`

Objective decomposition:

```json
{"term":"revenue","contract":"usg_new","t":3,"coef":25000.0,"var":"ship","value":40.0,"contribution":1000000.0}
{"term":"late_penalty","contract":"backlog_existing","t":3,"coef":2000.0,"var":"backlog","value":10.0,"contribution":-20000.0}
```

#### `evidence/bottlenecks.jsonl`

Derived table from `con_rows`:

```json
{"resource":"propellant","first_binding_t":2,"max_utilization":1.41}
```

---

## 7) Baseline Mechanism (only if explicitly provided)

Requirement: do not compute comparisons unless baseline is explicitly named. Implement:

* `desk run ... --baseline out/base`
* Baseline diff generation is a pure post-process: join on keys, subtract numeric fields.

---

## 8) POC Base Data (copy-paste starter)

### `book/base.yaml` (single SKU via BOM; monthly horizon; 3 contracts; 4 options)

```yaml
periods: [m01,m02,m03,m04,m05,m06,m07,m08,m09,m10,m11,m12]

assumptions:
  production_equals_shipments: true

resources:
  metal_parts:
    kind: component
    availability: [60,60,60,60,60,60,60,60,60,60,60,60]
    unit_cost:    [4000,4000,4000,4000,4000,4000,4000,4000,4000,4000,4000,4000]

  propellant:
    kind: component
    availability: [120,120,120,120,120,120,120,120,120,120,120,120]
    unit_cost:    [50,50,50,50,50,50,50,50,50,50,50,50]

  cash:
    kind: budget
    availability: [0,0,0,0,0,0,0,0,0,0,0,0]

bom:
  components:
    metal_parts: 1.0
    propellant: 2.0

demand:
  backlog_existing:
    units:        [80,80,80,60,60,60,40,40,40,40,40,40]
    unit_revenue: [15000,15000,15000,15000,15000,15000,15000,15000,15000,15000,15000,15000]
    late_penalty: [2000,2000,2000,2000,2000,2000,2000,2000,2000,2000,2000,2000]
    priority_weight: 10
    selectable: false

  usg_new:
    units:        [0,0,0,0,0,0,0,0,0,0,0,0]
    unit_revenue: [25000,25000,25000,25000,25000,25000,25000,25000,25000,25000,25000,25000]
    late_penalty: [5000,5000,5000,5000,5000,5000,5000,5000,5000,5000,5000,5000]
    priority_weight: 100
    selectable: true

  low_margin:
    units:        [40,40,40,40,40,40,40,40,40,40,40,40]
    unit_revenue: [12000,12000,12000,12000,12000,12000,12000,12000,12000,12000,12000,12000]
    late_penalty: [500,500,500,500,500,500,500,500,500,500,500,500]
    priority_weight: 1
    selectable: true

options:
  metal_carrollton:
    enabled: true
    must_select: false
    earliest_start: 0
    latest_start: 2
    exclusive_group: metal_short_term
    deltas:
      metal_parts: [0,50,50,50,50,50,50,50,50,50,50,50]
      cash:       [-5000000,0,0,0,0,0,0,0,0,0,0,0]

  metal_mesquite:
    enabled: true
    must_select: false
    earliest_start: 0
    latest_start: 2
    exclusive_group: metal_short_term
    deltas:
      metal_parts: [0,45,45,45,45,45,45,45,45,45,45,45]
      cash:       [-4000000,0,0,0,0,0,0,0,0,0,0,0]

  grant_awarded:
    enabled: false
    must_select: false
    earliest_start: 0
    latest_start: 0
    deltas:
      cash: [50000000,0,0,0,0,0,0,0,0,0,0,0]

  pretis_invest:
    enabled: true
    must_select: false
    earliest_start: 0
    latest_start: 6
    requires: [grant_awarded]
    deltas:
      propellant: [0,0,20,40,60,60,60,60,60,60,60,60]
      cash:       [-10000000,0,0,0,0,0,0,0,0,0,0,0]

objective: max_revenue
```

### Scenario variants (POC)

* `scenarios/base.yaml` (empty ops; used for baseline run)
* `scenarios/usg_award.yaml`
* `scenarios/grant.yaml`
* `scenarios/pretis_force.yaml`
* `scenarios/carrollton_1w.yaml`, `_1m.yaml`, `_6m.yaml`
* `scenarios/mesquite_1w.yaml`, `_1m.yaml`, `_6m.yaml`

Example `scenarios/usg_award.yaml`:

```yaml
base: book/base.yaml
ops:
  - op: replace
    path: /demand/usg_new/units
    value: [0,0,40,40,40,40,40,40,40,40,40,40]
  - op: replace
    path: /options/grant_awarded/enabled
    value: true
```

Example `scenarios/grant.yaml`:

```yaml
base: book/base.yaml
ops:
  - op: replace
    path: /options/grant_awarded/enabled
    value: true
  - op: replace
    path: /options/grant_awarded/must_select
    value: true
```

Example `scenarios/carrollton_6m.yaml` (monthly approximation):

```yaml
base: book/base.yaml
ops:
  - op: replace
    path: /options/metal_carrollton/earliest_start
    value: 6
  - op: replace
    path: /options/metal_carrollton/latest_start
    value: 6
```

---

## 9) Implementation Steps (execute in order; stop when complete)

### Step 1 — Repo wiring + dependencies (uv)

1. Locate the `desk` CLI entrypoint.
2. Ensure deps exist (add via uv if missing):

   * YAML parsing (`pyyaml` or `ruamel.yaml`)
   * JSON Schema validation (`jsonschema`)
   * MILP solver (`pulp` + CBC) **or reuse existing solver**
3. Create module boundaries (or adapt existing):

   * `schema.py` — JSON schemas + semantic validation
   * `patch.py` — apply ops
   * `catalog.py` — emit patchable paths + enums
   * `model.py` — build MILP, solve
   * `evidence.py` — export evidence tables
   * `diff.py` — optional baseline diffs

**Done when:** `desk --help` shows `catalog`, `validate`, `run` commands (or equivalent).

---

### Step 2 — Implement JSON Schemas (Book + Scenario)

1. Encode the Book and Scenario schemas per section 2.
2. Enforce enums for objective and resource kinds. 
3. Add schema validation function:

   * `validate_schema_book(book) -> [errors]`
   * `validate_schema_scenario(scn) -> [errors]`

**Done when:** invalid YAML produces machine-readable errors from `desk validate --json`.

---

### Step 3 — Implement semantic validation

Implement rules in section 3:

* series lengths
* reference existence (BOM/resources, multipliers/resources, options/resources, requires/options)
* start windows valid

**Done when:** `desk validate --json -b book/base.yaml` returns `{"ok": true}` for the starter base.

---

### Step 4 — Implement Patch Engine (`replace`, `shift`)

1. Define JSON-pointer parsing for paths.
2. Implement `replace(path,value)`:

   * set the node at path to value
3. Implement `shift(path,k)`:

   * requires target is list length T
   * shift **right** by k if k>0: `new[i]=old[i-k]` else fill 0
   * shift **left** by -k if k<0
4. Enforce whitelist: patch paths must appear in `catalog.patchable_paths`.

**Done when:** scenario ops apply deterministically and validation passes afterward.

---

### Step 5 — Implement `desk catalog --json`

Given `book/base.yaml`, emit:

* enums
* ids
* periods length
* patchable_paths list (generated from IDs + templates)

**Done when:** catalog output enables codex to generate valid paths without guessing.

---

### Step 6 — Implement MILP build + solve (monthly horizon)

1. Parse **compiled** book (post patches).
2. Build variables:

   * `ship[c,t]`, `backlog[c,t]`, `start[o,t]`
   * `accept[c]` if selectable
3. Add constraints exactly as in section 5.
4. Build objective = `max_revenue` by default. 
5. Solve using CBC (or existing solver).

**Done when:** `desk run` produces feasible results for base and `usg_award.yaml`.

---

### Step 7 — Export `instance.json`, `results.json`, `summary.json`

* `instance.json` includes compiled book + objective + assumptions. 
* `results.json` includes:

  * `shipments[contract][t]`
  * `backlog[contract][t]`
  * `accept[contract]`
  * `selected_options` with chosen start period
  * `effective_availability[resource][t]`
  * `revenue`, `late_penalties`, `component_costs`
* `summary.json` includes:

  * objective value
  * first binding bottleneck period for each resource (from evidence)
  * chosen option summary
  * unmet demand totals

**Done when:** these three files exist and are populated.

---

### Step 8 — Export Evidence Tables (explainability core)

Export the evidence files per section 6:

* `var_values.jsonl`
* `con_rows.jsonl`
* `coefficients.jsonl`
* `obj_terms.jsonl`
* `bottlenecks.jsonl`

Implementation notes:

* Constraint rows: compute LHS by evaluating constraint expression at solution; RHS from constraint; slack/utilization.
* Coefficients: when building each constraint, also record (con_key, var_key, coef, source).
* Objective terms: record revenue/penalty/cost terms when building objective.

**Done when:** evidence files exist and contain rows that can explain:

* why propellant binds (capacity constraint rows)
* why an option was chosen (objective + feasibility)
* why “not enough shipments” (binding constraints + coefficients)

---

### Step 9 — Baseline diffs (only when `--baseline` provided)

1. Load baseline evidence tables
2. Join on row keys and emit `.delta.jsonl` with numeric field deltas
3. Do nothing if `--baseline` absent

**Done when:** running with baseline produces `out/<run>/diff/*`.

---

### Step 10 — Codex-cli Skill Contracts (prompt → scenario; result → explanation)

#### Skill: prompt → scenario

**Inputs:**

* Natural language prompt
* `desk catalog --json` output
* Base scenario template:

  ```yaml
  base: book/base.yaml
  ops: []
  ```

**Rules:**

* Only emit ops with paths from `patchable_paths`
* After writing scenario YAML, run `desk validate --json -b book/base.yaml -s scenario.yaml`
* If errors, fix and retry until ok

#### Skill: result → explanation

**Inputs:**

* `out/<run>/summary.json`
* `out/<run>/evidence/con_rows.jsonl`
* `out/<run>/evidence/coefficients.jsonl`
* `out/<run>/evidence/obj_terms.jsonl`
  **Output:**
* Explanation narrative + tables (agent-side), grounded strictly in evidence rows

---

## 10) Demo Script (what to run live)

1. Baseline:

```bash
desk run -b book/base.yaml -s scenarios/base.yaml -o out/base
```

2. “All-in” scenario (codex generates `scenarios/demo.yaml`):

```bash
desk catalog --json -b book/base.yaml > out/catalog.json
# codex-cli reads out/catalog.json + prompt → scenarios/demo.yaml
desk run -b book/base.yaml -s scenarios/demo.yaml -o out/demo --baseline out/base
```

3. Show:

* `out/demo/summary.json`
* `out/demo/evidence/con_rows.jsonl` (propellant binding month)
* `out/demo/evidence/coefficients.jsonl` (why binding)
* `out/demo/evidence/obj_terms.jsonl` (tradeoffs / revenue vs penalty)
* `out/demo/results.json` (selected option: Carrollton vs Mesquite, Pretis invest, accept contracts)

---

## 11) “Done” Checklist (stop when all are true)

* [ ] `desk catalog --json` emits enums + patchable paths + ids
* [ ] `desk validate --json` returns structured errors and passes starter base
* [ ] `replace` and `shift` ops apply correctly and are path-whitelisted
* [ ] `desk run` produces `instance.json`, `results.json`, `summary.json`
* [ ] Evidence tables exist and are internally consistent
* [ ] Baseline diffs only produced when `--baseline` provided
* [ ] The demo answers: metal choice timing, propellant bottleneck month, Pretis investment effect, contract tradeoffs, grant enabling via options/budget

---
