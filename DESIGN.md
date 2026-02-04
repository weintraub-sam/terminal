# Capacity Desk Demo — Canonical Build Spec (Repo-Ready)

**File name suggestion:** `docs/capacity_desk_demo.md`
**Goal:** A robust, offline, terminal-first “capacity underwriting playground” for vertical integration decisions under opaque constraints.
**Scope (hard):** 1 SKU, 5-component BOM, 8 quarters, metal + propellant hardest constraints.

---

## 0) Decision Log: Baseline vs Competing Proposal (What We Keep / Drop)

This section exists so a coding agent can implement without re-litigating architecture.

### A. Determinism vs “Stochastic MILP”

**Baseline (chosen):** *Deterministic MILP per scenario* + *scenario packs* + *risk modes* + *controlled re-solves*.
**Competing:** Two-stage stochastic MILP (PySP), probabilities, EVPI/VSS, progressive hedging.

**Why we do NOT build full stochastic MILP for the 1-day demo**

* **Demo thesis requires determinism & low risk.** A stochastic model is still “deterministic” given fixed scenarios/probabilities, but it increases complexity (scenario tree plumbing, first/second stage coupling, decomposition tooling) and raises “why these probabilities?” debates.
* **Executive wow comes from translation + explainability, not theoretical optimality.** We can *simulate hedging behavior* with deterministic stress packs and “lock-actions worst-case” analysis without implementing a full stochastic engine.

**What we DO adopt from the stochastic framing**

* The **two-stage mental model** is useful:

  * Stage 1 (“here-and-now”): choose options (build/acquire/partner/buy/finance).
  * Stage 2 (“recourse”): production/fulfillment decisions respond to the realized scenario.
* We implement this *operationally* via:

  1. Solve “base” to pick actions.
  2. **Lock actions** and re-solve across stress scenarios (“what happens if reality changes?”).
  3. Report worst-case / best-case / median outcomes.

**Optional extension (post-demo / if time remains):** a deterministic multi-scenario “hedged plan” mode (shared option decisions + scenario-specific production) with optional scenario weights. See §12.

---

### B. Pyomo/PySP vs PuLP (library choice)

**Baseline (chosen):** PuLP + a local MILP solver (HiGHS preferred; CBC fallback).
**Competing:** Pyomo + PySP.

**Why PuLP for the demo**

* **Fastest path to a robust sliver.** Fewer moving parts, simpler packaging, less risk.
* **Our instance is tiny.** We don’t need PySP or advanced decomposition.
* **Explainability we need is re-solves, not duals.** (MIP duals are not reliable; we’ll use forced on/off re-solves.)

**What we keep from the Pyomo proposal**

* “Model is data-indexed and time-phased.”
* “Slack-based infeasibility diagnosis.”
* “Sensitivity sweeps / VOI ranking.”
* Clear separation of solver service from ingestion/explainer.

---

### C. Procurement & inventory vs aggregated component capacities

To harden/simplify, we choose a **middle ground**:

* We model **5 components explicitly** (BOM gating), but we **do not** implement full purchase-order/inventory lead-time dynamics for day-1.
* Instead, the canonical book provides **effective component availability per quarter** (with low/base/high), and options modify those availability curves with lead time + ramp.

This keeps:

* BOM realism (metal + propellant gating is visible),
* Lead time realism (options delay/ramp),
* Minimal model risk (no inventory edge cases).

---

## 1) Product Statement (One Sentence)

Build a terminal-style, offline “capacity desk” that turns a messy book of estimates into deterministic optimization results and explainability artifacts, enabling executives to compare build/acquire/partner/buy options under metal + propellant bottlenecks over 8 quarters.

**Positioning (Explicit)**
This is not a financial model. It is an operational feasibility and decision engine that translates investment choices into constrained throughput outcomes, and explains which constraints bind and why. The primary user job is to choose the option set that clears backlog fastest under lead-time, BOM, and budget limits, then stress-test it with scenarios.

**Questions This Answers**
- What happens to throughput/backlog when a specific supply source becomes available on a given lead time and ramp.
- When a specific component (e.g., propellant) becomes the binding bottleneck and how much it limits shipments.
- Whether a targeted investment (e.g., Pretis) clears existing backlog within capex and time constraints.

---

## 2) Non-Goals (Scope Guardrails)

* No multi-SKU. No multi-site network flow. No streaming data. No auth. No enterprise integration.
* No stochastic solver or Monte Carlo in the MVP.
* No “copilot UI.” AI is optional, sidecar-only, and never modifies solver math.
* No attempt to be financially precise; we are directionally correct, with explicit provenance/confidence.

---

## 3) UX: Terminal Workflow (“Book → Solve → Explain → Act”)

### Core CLI commands (must exist)

* `desk validate book/base.yaml`
* `desk compile book/base.yaml --risk base > out/instance.json`
* `desk solve out/instance.json > out/results.json`
* `desk explain out/instance.json out/results.json --pack packs/thursday_metal.yaml`
* `desk report out/ --open` (renders offline HTML)

### What the user experiences

* A “terminal desk” that prints headline KPIs (fulfilled units, backlog, binding constraints).
* A polished offline HTML report with:

  * Bottleneck heatmap by quarter
  * Lost-units waterfall attribution
  * Option marginal value (forced on/off re-solves)
  * Scenario pack comparison table
  * “What must change” infeasibility diagnosis

---

## 4) Repo Layout (Canonical)

```
capacity-desk/
  book/
    base.yaml
  scenarios/
    add_contract_q3.yaml
    slip_metal_1q.yaml
    slip_propellant_1q.yaml
    pretis_control_risk_on.yaml
    pretis_control_risk_off.yaml
    distressed_asset_close_q1.yaml
    distressed_asset_close_q4.yaml
    mesquite_delayed.yaml
    capex_tight.yaml
  packs/
    thursday_metal.yaml
    demo_5min.yaml
  src/
    schema.py
    compiler.py
    patches.py
    solver.py
    explain.py
    report.py
    cli.py
    utils_hash.py
  out/                 # gitignored
  assets/
    report.css
  tests/
    test_schema.py
    test_patch_apply.py
    test_solver_determinism.py
    test_demo_pack_smoke.py
  README.md
  docs/
    capacity_desk_demo.md   # this file
```

---

## 5) Canonical Data Model (“Book”)

### 5.1 Types (normalize uncertainty + provenance)

All uncertain scalars use:

```yaml
ScalarRange:
  low:  <number>
  base: <number>
  high: <number>
  units: "<string>"
  confidence: <0..1>
  provenance: "<string>"
  notes: "<string optional>"
```

A “risk mode” selects low/base/high deterministically:

* `optimistic` → `low` for lead times, `high` for capacities (configurable per field)
* `base` → `base`
* `conservative` → `high` for lead times, `low` for capacities

> Keep it explicit and deterministic: risk mode is a pure mapping rule, not a probability model.

---

### 5.2 Book schema (minimal, demo-complete)

#### A) Metadata

```yaml
meta:
  horizon_quarters: 8
  sku_id: "SKU1"
  currency: "USD"
  created_at: "2026-02-03"
```

#### B) Time buckets

```yaml
quarters:
  - Q1
  - Q2
  - Q3
  - Q4
  - Q5
  - Q6
  - Q7
  - Q8
```

#### C) Demand (contract classes)

Demand is still for one SKU; “contract_class” changes priority and resource multipliers.

```yaml
demand:
  - contract_id: "base_m795_like"
    contract_class: "M795_like"
    priority_weight: 1.0
    resource_multipliers:
      metal: 1.0
      propellant: 1.0
      assembly: 1.0
    units_by_quarter:
      Q1: {low: 6000, base: 8000, high: 10000, units: "rounds", confidence: 0.6, provenance: "synthetic"}
      ...
```

#### D) BOM (5 components)

Each component consumes 1 unit per SKU for demo simplicity.

```yaml
bom:
  - component_id: "C1"
    name: "Metal body"
    units_per_sku: 1.0
  - component_id: "C2"
    name: "Fuze/electronics"
    units_per_sku: 1.0
  - component_id: "C3"
    name: "Energetics fill"
    units_per_sku: 1.0
  - component_id: "C4"
    name: "Propellant"
    units_per_sku: 1.0
  - component_id: "C5"
    name: "Final assembly kit"
    units_per_sku: 1.0
```

#### E) Baseline component availability (the key simplification)

Availability is “units of component available to consume this quarter.”

```yaml
component_availability:
  - component_id: "C1"   # metal
    units_by_quarter:
      Q1: {low: 5000, base: 7000, high: 9000, units: "units", confidence: 0.5, provenance: "synthetic"}
      ...
  - component_id: "C4"   # propellant
    units_by_quarter:
      Q1: {low: 5500, base: 7500, high: 9500, units: "units", confidence: 0.5, provenance: "synthetic"}
      ...
  - component_id: "C2"   # others high so non-binding in MVP
    units_by_quarter:
      Q1: {low: 999999, base: 999999, high: 999999, units: "units", confidence: 0.2, provenance: "assumed"}
      ...
```

#### F) Internal capacity constraints (optional but recommended)

We keep these separate from components to show “assembly/people” as potential binders.

```yaml
constraints:
  - constraint_id: "assembly"
    units_by_quarter:
      Q1: {low: 9000, base: 10000, high: 11000, units: "rounds", confidence: 0.5, provenance: "synthetic"}
      ...
  - constraint_id: "people"
    units_by_quarter:
      Q1: {low: 100, base: 120, high: 140, units: "fte", confidence: 0.4, provenance: "synthetic"}
      ...
```

#### G) Budgets (capex + cash + people)

Keep capex as the binding “enabler” for choices.

```yaml
budgets:
  - budget_id: "capex"
    units_by_quarter:
      Q1: {low: 5, base: 8, high: 12, units: "USD_millions", confidence: 0.6, provenance: "synthetic"}
      ...
  - budget_id: "people"
    units_by_quarter:
      Q1: {low: 120, base: 140, high: 160, units: "fte", confidence: 0.5, provenance: "synthetic"}
      ...
```

#### H) Options ledger (finite menu)

Each option:

* starts in a quarter (binary),
* has DD + build/integration duration,
* then adds capacity to constraints/components via a ramp curve,
* consumes capex + people during execution,
* may have scenario-dependent multipliers (political risk, timing slip).

```yaml
options:
  - option_id: "equip_long_lead"
    type: "buy"        # build/acquire/partner/buy/finance
    description: "Buy long-lead equipment from supplier"
    dd_quarters: 1
    build_quarters: 2
    earliest_start: "Q1"
    latest_start: "Q6"
    ramp: [0,0,0.3,0.7,1.0,1.0,1.0,1.0]   # relative to completion
    effects:
      component_capacity_delta:
        C1:  {units: "units", delta_base: 4000}   # adds metal bodies per quarter at full ramp
    costs:
      capex_USD_millions_by_quarter: [5,3,0,0,0,0,0,0]
      people_fte_by_quarter:         [10,10,5,0,0,0,0,0]
    risk_tags: ["timing_slip"]

  - option_id: "pretis_install"
    type: "partner"
    description: "Install equipment at Pretis (control risk)"
    dd_quarters: 1
    build_quarters: 1
    earliest_start: "Q1"
    latest_start: "Q6"
    ramp: [0,0.6,1.0,1.0,1.0,1.0,1.0,1.0]
    effects:
      component_capacity_delta:
        C1: {units: "units", delta_base: 3500}
    costs:
      capex_USD_millions_by_quarter: [3,2,0,0,0,0,0,0]
      people_fte_by_quarter:         [6,6,3,0,0,0,0,0]
    risk_tags: ["political_control"]

  - option_id: "distressed_asset"
    type: "acquire"
    description: "Acquire distressed asset; timing uncertain"
    dd_quarters: 1
    build_quarters: 1
    earliest_start: "Q1"
    latest_start: "Q8"     # scenario can tighten via patch
    ramp: [0,0.4,0.8,1.0,1.0,1.0,1.0,1.0]
    effects:
      component_capacity_delta:
        C1: {units: "units", delta_base: 6000}
    costs:
      capex_USD_millions_by_quarter: [10,0,0,0,0,0,0,0]
      people_fte_by_quarter:         [15,10,5,0,0,0,0,0]
    risk_tags: ["timing_slip","integration_risk"]

  - option_id: "mesquite_facility"
    type: "buy"
    description: "Mesquite facility option"
    dd_quarters: 2
    build_quarters: 2
    earliest_start: "Q1"
    latest_start: "Q6"
    ramp: [0,0,0.2,0.5,0.8,1.0,1.0,1.0]
    effects:
      component_capacity_delta:
        C1: {units: "units", delta_base: 9000}
    costs:
      capex_USD_millions_by_quarter: [12,8,4,0,0,0,0,0]
      people_fte_by_quarter:         [20,20,10,0,0,0,0,0]
    risk_tags: ["timing_slip"]

  - option_id: "propellant_expand"
    type: "build"
    description: "Propellant capacity expansion"
    dd_quarters: 1
    build_quarters: 2
    earliest_start: "Q1"
    latest_start: "Q6"
    ramp: [0,0,0.3,0.7,1.0,1.0,1.0,1.0]
    effects:
      component_capacity_delta:
        C4: {units: "units", delta_base: 5000}
    costs:
      capex_USD_millions_by_quarter: [6,4,2,0,0,0,0,0]
      people_fte_by_quarter:         [8,8,4,0,0,0,0,0]

  - option_id: "financing_event"
    type: "finance"
    description: "Optional financing enabling higher capex budget"
    dd_quarters: 0
    build_quarters: 0
    earliest_start: "Q1"
    latest_start: "Q4"
    ramp: [1,1,1,1,1,1,1,1]
    effects:
      budget_delta:
        capex_USD_millions_by_quarter: [10,10,10,10,0,0,0,0]
    costs:
      capex_USD_millions_by_quarter: [0,0,0,0,0,0,0,0]
      people_fte_by_quarter:         [0,0,0,0,0,0,0,0]
```

---

## 6) Scenario System (Deterministic Patches)

### 6.1 Patch format

Use a simple YAML “replace” patch list (deterministic, easy to author):

```yaml
# scenarios/add_contract_q3.yaml
scenario_id: "add_contract_q3"
description: "Add demand shock starting Q3"
ops:
  - op: replace
    path: demand[base_m795_like].units_by_quarter.Q3.base
    value: 14000
  - op: replace
    path: demand[base_m795_like].units_by_quarter.Q3.high
    value: 17000
```

### 6.2 Packs

A pack is an ordered list of scenarios to run + report.

```yaml
# packs/thursday_metal.yaml
pack_id: "thursday_metal"
scenarios:
  - {scenario: "pretis_control_risk_on",  risk: "conservative"}
  - {scenario: "pretis_control_risk_off", risk: "base"}
  - {scenario: "distressed_asset_close_q1", risk: "base"}
  - {scenario: "distressed_asset_close_q4", risk: "base"}
  - {scenario: "mesquite_delayed", risk: "conservative"}
  - {scenario: "slip_metal_1q", risk: "conservative"}
```

### 6.3 Control-risk + timing uncertainty modeling (Thursday requirements)

* **Pretis political/control risk:** scenario modifies an effectiveness multiplier on `pretis_install` effects, e.g. `delta_base *= 0.6` and/or enforces an “availability cap” (optional).
* **Long-lead supplier timing risk:** scenario increases `dd_quarters` or `build_quarters`, or shifts the ramp by +1 quarter.
* **Distressed asset timing:** scenario tightens `earliest_start/latest_start` (e.g. only start Q1 vs earliest Q4).
* **Mesquite option:** scenario shifts earliest start or stretches ramp.

> Keep these as **data patches**, not solver logic.

---

## 7) Deterministic MILP (MVP Formulation)

### 7.1 Variables

* `x[t] >= 0` : units produced in quarter `t`
* `ship[t] >= 0` : units shipped in quarter `t`
* `backlog[t] >= 0` : unmet demand carried forward
* `y[o,t] ∈ {0,1}` : start option `o` in quarter `t` (at most one start per option)
* Optional (for infeasibility diagnosis):

  * `slack_component[c,t] >= 0`
  * `slack_budget[b,t] >= 0`
  * penalize heavily

### 7.2 Effective capacities (precomputed deterministically in compiler)

For each quarter:

* Baseline component availability: `A_base[c,t]`
* Option-induced delta availability: `ΔA[o,c,t]` from start time, durations, and ramp
* Scenario multipliers (e.g. Pretis control risk): applied in compiler as scaling factors

Then:

* `A_eff[c,t] = A_base[c,t] + Σ_o Σ_τ y[o,τ] * ΔA[o,c,t | start=τ]`

Similarly for budgets:

* `Capex_eff[t] = Capex_base[t] + Σ finance options ...`

### 7.3 Constraints

**BOM gating (5 components):**
For each quarter `t` and component `c`:

* `x[t] * units_per_sku[c] <= A_eff[c,t] + slack_component[c,t]`

**Assembly capacity (optional but recommended):**

* `x[t] <= Assembly_eff[t] + slack_assembly[t]`

**Demand, shipping, backlog:**

* `ship[t] <= x[t]`
* `backlog[t] = backlog[t-1] + Demand[t] - ship[t]`
* `backlog[Q0] = 0`

**Option start rules:**

* `Σ_t y[o,t] <= 1`
* `y[o,t] = 0` if `t` outside `[earliest_start, latest_start]`

**Budgets:**
For each quarter `t`:

* `Σ_o Σ_τ y[o,τ] * capex_cost[o,t | start=τ] <= Capex_eff[t] + slack_budget[capex,t]`
* `Σ_o Σ_τ y[o,τ] * people_cost[o,t | start=τ] <= People_eff[t] + slack_budget[people,t]`

### 7.4 Objective (directionally price-agnostic)

Maximize shipped units, penalize backlog and slacks, lightly penalize capex (optional):

* Maximize:

  * `Σ_t ship[t] * demand_priority_weight[t]`
  * `- BIG_M * Σ slacks`
  * `- λ * Σ capex_spend` (small λ, so we don’t “buy nothing”)

> Keep the objective simple and stable. The demo’s value is “what binds + which action changes it,” not perfect cost accounting.

---

## 8) Explainability (Deterministic, via Controlled Re-Solves)

All explainability is computed from:

1. The baseline solve,
2. A small number of re-solves with explicit forced constraints.

### 8.1 Bottleneck heatmap (required)

For each `c,t` compute utilization:

* `util[c,t] = (x[t] * units_per_sku[c]) / max(A_eff[c,t], eps)`
  Plot quarters vs components + assembly + capex + people (if modeled).

### 8.2 Lost-units waterfall (required)

Run a deterministic sequence:

1. Solve baseline → `TotalShip`
2. Relax metal availability to huge → solve → `Ship_metal_relaxed`
3. Relax propellant → solve
4. Relax assembly → solve
   Waterfall bars show gains. No probability claims.

### 8.3 Option marginal value (required)

For each key option `o`:

* **Force OFF:** add `Σ_t y[o,t] = 0`
* **Force ON:** add `Σ_t y[o,t] = 1` (and optionally constrain start to a chosen quarter)
  Report:
* Δ shipped, Δ backlog
* “Time-to-impact” (first quarter where `A_eff` increases)
* Capex profile

### 8.4 Value-of-information ranking (nice-to-have)

Sweep 3–5 uncertain parameters (e.g. metal delta size, pretis multiplier, timing slip).
Measure:

* objective change
* whether the chosen option set changes (“decision flip”)

### 8.5 Infeasible diagnosis (required if infeasibility possible)

Enable slacks with huge penalty and report the minimal slacks needed:

* “Need +2,000 metal units in Q3” or “Need +$8M capex in Q2”

---

## 9) Thursday Metal Parts Brief (Outputs to Generate)

Generate a one-page section in the report and a terminal summary:

* **Decision tree:** 4 metal pathways (long-lead equipment, Pretis install/control risk, distressed asset timing, Mesquite option)
* **Key sensitivities:** lead time, control multiplier, ramp slope, capex, people, throughput
* **Stakeholder questions list** (copied verbatim into report)
* **How to represent product-mix tension:** run scenario pack that toggles contract class multipliers (M795_like vs M107_like vs exquisite_like) while still 1 SKU

---

## 10) Architecture: Hard Separation of Determinism

### 10.1 Modules

* `schema.py`: Pydantic models + validation
* `compiler.py`: risk mode mapping + precompute effective capacity curves + output `instance.json`
* `patches.py`: apply YAML patches deterministically
* `solver.py`: pure solve `instance.json -> results.json`
* `explain.py`: controlled re-solves + artifacts -> `explain.json`, charts
* `report.py`: offline HTML bundle from templates
* `cli.py`: command entrypoints

### 10.2 Determinism guarantees (must implement)

* All derived arrays sorted deterministically (stable order of quarters/options/components).
* Solver is configured deterministically:

  * single thread if possible
  * consistent solver backend
  * fixed tolerances as needed
* Output includes a run manifest:

  * `input_hash`, `git_sha`, `solver_name/version`, `timestamp`, `scenario_id`, `risk_mode`

### 10.3 Optional AI sidecar (explicitly non-blocking)

* Sidecar may propose:

  * new patch files
  * narrative summaries of results
* Sidecar may NOT:

  * modify solver formulation
  * write directly into `instance.json` without going through patch compiler + validation

---

## 11) XP Plan: Robust Sliver Around a Value-Add Milestone

### 11.1 Value-Add Milestone (M1) — “One solve that changes a decision”

**Definition of Done**

* `desk solve book/base.yaml --risk base` runs offline in <10s
* Output shows:

  * backlog exists
  * metal & propellant bind in different quarters
  * at least one option is selected that increases shipped units
* `desk report` produces a readable offline HTML file

**This is the first milestone; everything else is secondary.**

### 11.2 Iteration plan (small steps, always runnable)

#### Iteration 1 (M1): Vertical slice

1. Implement schema validation for `base.yaml`
2. Implement compiler: risk mode mapping + effective capacities (baseline only)
3. Implement solver MILP (x, ship, backlog, y)
4. Implement minimal report (KPIs + backlog chart)

#### Iteration 2 (M2): Scenarios + packs

5. Implement patch apply
6. Implement pack runner and a comparison table

#### Iteration 3 (M3): Explainability that wows

7. Bottleneck heatmap
8. Option forced on/off marginal values (at least 2 options)
9. Lost-units waterfall (metal vs propellant vs assembly)

#### Iteration 4 (M4): Thursday metal pack polish

10. Add Pretis control risk multiplier scenario
11. Add distressed timing scenarios
12. Add Mesquite delayed scenario
13. Add “product class” multiplier toggles in demand scenarios

### 11.3 Cut lines (if time collapses)

* Cut VOI ranking first.
* Cut infeasibility slacks if not needed (but keep if any scenario can go infeasible).
* Cut assembly/people budgets if they don’t bind—keep capex only.
* Cut all but 2 options (acquire vs build) if needed to preserve narrative.

---

## 12) Optional Extension: “Hedged Plan” Mode (Deterministic Multi-Scenario)

If (and only if) M3 is done early:

**Goal:** choose a single set of options that performs well across a scenario pack.

**Mechanics**

* Introduce scenarios `s ∈ S` in a single MILP:

  * Shared stage-1 vars: `y[o,t]`
  * Scenario-specific stage-2 vars: `x[s,t], ship[s,t], backlog[s,t]`
* Objective options:

  * Minimize expected backlog with optional weights `w[s]`
  * Or minimize worst-case backlog using auxiliary variable `Z >= backlog[s,t]` (minimax)

This achieves the “stochastic MILP feel” without PySP:

* still deterministic,
* still small,
* still offline,
* no decomposition required at tiny sizes.

---

## 13) Demo Script Requirements (Must Support)

The CLI + report must enable these live interactions:

1. **Add a contract in Q3**

* Apply `scenarios/add_contract_q3.yaml`
* Re-solve
* Show changed bottleneck heatmap + chosen options

2. **Slip metal or propellant ramp by 1 quarter**

* Apply `scenarios/slip_metal_1q.yaml` *or* `scenarios/slip_propellant_1q.yaml`
* Re-solve
* Show decision change or impact

3. **Choose between acquire vs build under capex**

* Apply `scenarios/capex_tight.yaml`
* Force-on comparisons:

  * `force distressed_asset ON` vs `force equip_long_lead ON`
* Show Δ shipped and capex profile in report

---

## 14) Testing & Hardening (Minimal but Real)

### 14.1 Tests (must exist)

* `test_schema.py`: `base.yaml` validates
* `test_patch_apply.py`: patch operations apply deterministically
* `test_solver_determinism.py`:

  * same input hash → same chosen options + same shipped totals (within small tolerance)
* `test_demo_pack_smoke.py`:

  * `packs/demo_5min.yaml` runs end-to-end and produces report artifacts

### 14.2 Golden outputs (recommended)

* Store a tiny `golden/` directory with:

  * expected chosen options list for baseline
  * expected shipped total for baseline (rounded)
    This prevents “LLM agent refactors” from silently breaking the narrative.

---

## 15) Implementation Notes (Practical Defaults)

* **Solver:** HiGHS preferred if available; CBC fallback.
* **Runtime:** keep scenario pack ≤ 10, forced re-solves ≤ 10 to stay fast.
* **Charts:** matplotlib only; save PNGs for offline HTML embedding.
* **Report:** Jinja2 template + CSS in `assets/report.css`.
* **No external calls:** everything runs offline.

---

## 16) Summary: What to Build First (Agent Checklist)

If you’re an LLM coding agent, do this in order and stop when each step passes tests:

1. Build schema + `desk validate`
2. Build compiler: risk mode mapping + effective capacity arrays
3. Build solver: baseline MILP produces backlog + selects at least one option
4. Build report: KPIs + backlog chart
5. Add patches + pack runner
6. Add bottleneck heatmap
7. Add forced on/off option marginal value (2 options minimum)
8. Add waterfall attribution
9. Add Thursday metal pack scenarios + one-page brief section in report

**If you only ship steps 1–4, you still have a coherent demo sliver.** Steps 5–9 are what make it “wowing.”

---
