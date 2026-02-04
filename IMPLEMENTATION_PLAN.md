# Desk Kernel Implementation Plan (Evidence-First MILP + Codex Skills)

This plan is the implementation target for a ruthless, minimal, explainable MILP wrapper that is easy for a Codex agent to extend via scenario patches.

## Fixed Decisions (From User)

- Keep the current **36-month horizon** and **period labels** in `book/base.yaml` (e.g. `2026-01 .. 2028-12`).
- Keep the current **patch path syntax** (e.g. `options[metal_carrollton].earliest_start`).
- Focus on an **evidence pipeline**; keep the current `report.html` workflow optional and non-core.

## Purpose

Build a terminal-first MILP runner where Codex can only change models via whitelisted patch ops and every run emits a joinable evidence bundle that can be explained downstream.

## Principles (Ruthless Simplification)

- Every line of code must justify itself: prefer deletion over addition.
- One ontology: `Book -> Scenario(ops) -> instance -> solve -> results -> evidence`.
- No plugin systems, no new “frameworks”, no “prototype” features.
- No second validation system: use Pydantic only (already in repo).
- No backwards-compat requirement: change CLI/output contracts if that reduces complexity.

## CLI Contract (Kernel Surface Area)

Only these commands must be rock solid:

1. `desk catalog book/base.yaml --json`
2. `desk validate book/base.yaml --json [--scenario scenarios/x.yaml]`
3. `desk run book/base.yaml --out-dir out/<run_id> [--scenario scenarios/x.yaml] [--baseline out/<base_id>] [--report]`

Notes:

- `--report` remains optional and should not be required for evidence generation.
- `--baseline` is opt-in; do not compute diffs unless it is provided.

## Data Contracts (Inputs)

### Book (`book/base.yaml`)

Keep the existing schema in `src/terminal/schema.py`:

- `periods: [str, ...]` (36 months)
- `resources: {<rid>: {kind, availability, unit_cost?}}`
- `bom: {components: {<rid>: float}}`
- `demand: {<cid>: {units, unit_revenue?, late_penalty?, priority_weight?, selectable?, resource_multipliers?}}`
- `options: {<oid>: {enabled?, must_select?, earliest_start, latest_start, exclusive_group?, requires?, deltas}}`
- `objective: max_ship|min_cum_backlog|max_revenue`

### Scenario (`scenarios/*.yaml`)

Keep existing schema:

- `scenario_id: str`
- `objective: optional objective override`
- `ops: [{op: replace|shift, path: str, value: any}]`

Hard rule:

- Scenarios only modify existing keys. The base book must contain “skeleton” contracts/options (e.g. `usg_new` with zero units) that scenarios can patch.

## Catalog Contract (Codex “Safe API”)

Implement `desk catalog --json` to output a single JSON object that includes:

- `objective_enum`: `["max_ship","min_cum_backlog","max_revenue"]`
- `resource_kind_enum`: `["component","constraint","budget","stock"]`
- `op_enum`: `["replace","shift"]`
- `periods`: the full list of 36 period labels and `horizon: 36`
- `ids`:
  - `resources`: list of resource IDs
  - `demand`: list of contract IDs
  - `options`: list of option IDs
  - `exclusive_groups`: list of unique group IDs present in options
- `patchable_paths`: explicit list of allowed patch paths (strings), generated from IDs

Patchable paths (minimal, high-leverage):

- `objective`
- `resources[<rid>].availability`
- `resources[<rid>].unit_cost`
- `demand[<cid>].units`
- `demand[<cid>].unit_revenue`
- `demand[<cid>].late_penalty`
- `demand[<cid>].selectable`
- `options[<oid>].enabled`
- `options[<oid>].must_select`
- `options[<oid>].earliest_start`
- `options[<oid>].latest_start`
- `options[<oid>].deltas[<rid>]`

Optional (only if needed for codex reliability):

- `patch_templates`: the same list but with `<rid>/<cid>/<oid>` placeholders for readability.

## Validate Contract (Machine-Readable, Not Prose)

Implement `desk validate --json` to return:

- Success: `{"ok": true}`
- Failure: `{"ok": false, "errors": [ ... ]}`

Errors must be structured (Pydantic errors + custom checks), never free-form paragraphs.

Validation behavior:

- Validate the book after applying scenario ops (if scenario provided).
- Enforce patch whitelist: every op path must be in `catalog.patchable_paths`.
- Enforce `shift` only targets list fields and preserves horizon length (see below).

## Solver Correctness Fix (Must Do)

Fix backlog semantics in `src/terminal/solver.py`.

Current bug:

- `ship[c,t] <= demand[c,t]` prevents shipping extra later to catch up backlog.

Required behavior:

- Backlog flow is fine, but shipments must be bounded by available backlog:
  - `ship[c,t] <= backlog[c,t-1] + demand[c,t]`

This change is required for “clear the backlog with investment” scenarios to be real.

## Patch Engine Fix (Must Do)

Fix `shift` in `src/terminal/patches.py`:

- Shifting must preserve list length.
- When shifting right by `k`, fill with zeros and truncate to original length.
- When shifting left by `k`, drop leading elements and pad trailing zeros to original length.
- Reject shifting non-list targets.

This prevents silent horizon misalignment.

## Evidence Bundle (The Product)

Every `desk run` must write:

- `out/<run_id>/instance.json`
- `out/<run_id>/results.json`
- `out/<run_id>/summary.json`
- `out/<run_id>/evidence/*.jsonl`

Evidence files must be JSONL with stable row keys (so diffs can join reliably).

### Required Evidence Files

1. `evidence/var_values.jsonl`

- Rows for:
  - `ship` per `contract,t`
  - `backlog` per `contract,t`
  - `start` per `option,t`
  - `accept` per `contract` (only for selectable contracts)

2. `evidence/con_rows.jsonl`

Minimal constraint families to support the demo story:

- `capacity` for `component` and `constraint` resources per `resource,t`
- `budget_nonneg` for `budget` resources per `resource,t`
- `stock_cum_nonneg` for `stock` resources per `resource,t`

Each row includes:

- `family`
- `key` fields (resource, t, period)
- `lhs`, `rhs`, `sense`, `slack`, `utilization`

Slack convention:

- Always `slack = rhs - lhs` for `<=` constraints.

3. `evidence/coefficients.jsonl`

Only for `capacity` constraints:

- One row per `(resource r, contract c, t)` with:
  - `con_family: "capacity"`
  - `con_key: {resource, t, period}`
  - `var: "ship"`
  - `var_key: {contract, t, period}`
  - `coef`
  - `source` string (small, deterministic)

4. `evidence/obj_terms.jsonl`

Decompose the objective into grounded terms:

- `revenue`: per `(contract,t)` term for `ship[c,t]`
- `late_penalty`: per `(contract,t)` term for `backlog[c,t]` (negative contribution)
- `component_cost`: per `(resource,contract,t)` or per `(resource,t)` (negative contribution)

Each row includes:

- `term`
- `keys` (contract/resource/t/period)
- `coef`
- `var`
- `value`
- `contribution` (signed)

5. `evidence/bottlenecks.jsonl`

Derived from `con_rows` utilization:

- `resource`
- `first_binding_t` and `first_binding_period`
- `max_utilization`

### Summary (`summary.json`)

Keep this tiny and deterministic. Suggested fields:

- `status`, `objective_name`, `objective_value`, `net_value`
- `selected_options` (option -> chosen start period or null)
- `accepted_contracts`
- `bottleneck` (resource + period + utilization)
- `notes` (optional short list of model assumptions, not prose)

## Baseline Diffs (Only If Explicit)

If `--baseline out/<base_id>` is provided to `desk run`, generate:

- `out/<run_id>/diff/con_rows.delta.jsonl`
- `out/<run_id>/diff/obj_terms.delta.jsonl`
- `out/<run_id>/diff/var_values.delta.jsonl`

Diff rule:

- Join on stable keys and subtract numeric fields.
- Do nothing if baseline is not provided.

## Codex Skills Packaging (Repo-Local)

Create two skills under `.codex/skills/`:

1. `.codex/skills/milp-scenario-from-prompt/SKILL.md`

- Must instruct the agent to:
  - Run `desk catalog book/base.yaml --json`
  - Emit scenario ops using only `patchable_paths`
  - Run `desk validate ... --json` until `ok=true`

2. `.codex/skills/milp-explain-milp-run/SKILL.md`

- Must instruct the agent to:
  - Read `summary.json` + `evidence/*.jsonl`
  - Answer questions by citing specific evidence rows/keys
  - Optionally write `out/<run_id>/explanation.md`

Keep SKILL.md bodies short; move schemas/examples into `references/` if needed.

## Implementation Steps (Minimal Diffs, High Leverage)

1. Add `catalog` command.
- Files:
  - Edit `src/terminal/cli.py` to add `catalog`
  - Add `src/terminal/catalog.py` to generate `patchable_paths` and enums

2. Make `validate` support scenarios + JSON output.
- Files:
  - Edit `src/terminal/cli.py` to accept `--scenario` and `--json`
  - Add a small helper to apply scenario ops then validate book
- Enforce patch whitelist during validation

3. Fix patch `shift` behavior.
- Files:
  - Edit `src/terminal/patches.py`

4. Fix solver backlog catch-up constraint.
- Files:
  - Edit `src/terminal/solver.py`

5. Add evidence writer and summary writer; integrate into `run`.
- Files:
  - Add `src/terminal/evidence.py` and `src/terminal/summary.py` (or one combined module if smaller)
  - Edit `src/terminal/cli.py` to write summary and evidence on every `run`
- Reuse existing computations from `src/terminal/report.py` only if it avoids duplication; do not let HTML concerns leak into kernel design

6. Add baseline diff (post-process).
- Files:
  - Add `src/terminal/diff.py`
  - Edit `src/terminal/cli.py` to call it only when `--baseline` is provided

7. Add repo skills.
- Files:
  - Add `.codex/skills/milp-scenario-from-prompt/SKILL.md`
  - Add `.codex/skills/milp-explain-milp-run/SKILL.md`

8. Update tests (small, high-signal).
- Add tests for:
  - `shift` preserves list length
  - backlog catch-up is possible (simple 2-period case)
  - validate rejects ops outside whitelist
  - `catalog.patchable_paths` contains the expected templates for known IDs
  - evidence JSONL row keys are stable and joinable

## Definition of Done (Demo-Ready)

- `desk catalog book/base.yaml --json` emits enums, IDs, periods, and a complete `patchable_paths`.
- `desk validate ... --json` returns `{ok:true}` for base + fails with structured errors for invalid scenario ops.
- `shift` never changes list length.
- Backlog can be cleared over time (shipping catch-up works).
- `desk run` always writes `instance.json`, `results.json`, `summary.json`, and `evidence/*.jsonl`.
- Baseline diffs are produced only when `--baseline` is provided.
- The two `.codex/skills/*/SKILL.md` exist and instruct Codex to use `catalog` + `validate` as hard rails.

