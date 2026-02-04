# Refined One-Shot Plan: Evidence Viewer + JSON View Specs (Afternoon)

> **Purpose:** Ship a demo that is auditability-first, local-first, and deterministic. Keep the MILP kernel untouched except for **report data output**. Move UI to a separate `viz/` app that renders JSON view specs via `json-render`.

This plan is aligned with `lean-design.md` and `IMPLEMENTATION_PLAN.md`:
- **Evidence and `report_data.json` are core.**
- **`report.html` is optional and should be removed or deprecated.**
- **No new frameworks inside the kernel.**

---

## 0) Scope and Non-Goals

**In scope**
- Generate `report_data.json` and `manifest.json` for any run.
- Build a minimal local viewer in `viz/` using json-render.
- Provide a default `view_spec.json` (hand-authored) that renders a credible executive dashboard.
- Add a `desk view` CLI command to launch the viewer (optional, but recommended for demo polish).

**Out of scope**
- Any backend service or hosted deployment.
- SQL/DuckDB query engine.
- AI-generated views in this iteration (we just need deterministic view specs).

---

## 1) File/Module Changes

### Kernel (Python, `src/terminal/`)
- **Keep**: `build_report_data(...)` and supporting compute helpers.
- **Remove** or **deprecate**: HTML + hardcoded view spec generation from `src/terminal/report.py`.
- **Add**: `manifest.json` writer (lightweight) in kernel.

### Viewer (new, `viz/`)
- New React app using `json-render` with a **small catalog**.
- Reads only:
  - `out/<run_id>/manifest.json`
  - `out/<run_id>/report_data.json`
  - `out/<run_id>/view_spec.json`

---

## 2) Implementation Steps (Sequential)

### Step 1 — Trim kernel report output (30–45 min)
1. Move data derivation helpers into a focused module:
   - `src/terminal/report_data.py` (new)
   - export `build_report_data(...)`, `write_report_data_json(...)`, and compute helpers.
2. Update `src/terminal/evidence.py` imports if needed.
3. Edit `src/terminal/cli.py`:
   - keep generating `report_data.json` on `--report`
   - stop generating `report_view.json` and `report.html`
4. Optionally keep `cmd_report` but make it only emit `report_data.json`.

**Definition of done:** running `desk run ... --report` writes `report_data.json` only.

---

### Step 2 — Add `manifest.json` (15–30 min)
1. Add a small helper in kernel (e.g., `src/terminal/manifest.py`) to write:
   ```json
   {
     "schema_version": "1",
     "generated_at": "...",
     "datasets": {
       "report_data": "report_data.json",
       "instance": "instance.json",
       "results": "results.json",
       "summary": "summary.json",
       "evidence": "evidence/"
     }
   }
   ```
2. Update `desk run` to write `manifest.json` alongside outputs.

**Definition of done:** `out/<run_id>/manifest.json` always exists.

---

### Step 3 — Create `viz/` viewer with json-render (60–90 min)
1. Create `viz/` using Vite + React.
2. Install deps:
   - `npm install`
   - `npm install @json-render/core @json-render/react zod`
   - (optional) `plotly.js-dist` for charts
3. Create a minimal component catalog:
   - `Page`, `Section`, `KPI`, `TimeSeries`, `Table`
4. Implement component registry:
   - `KPI` reads `valuePath` via json-render `DataProvider`
   - `TimeSeries` renders a Plotly chart
   - `Table` renders HTML table from `datasetPath`

**Definition of done:** `npm run dev` shows a page rendered from `view_spec.json` and `report_data.json`.

---

### Step 4 — Default view spec for demo (30–45 min)
Create `out/<run_id>/view_spec.json` (or `viz/default_view_spec.json`) with:
1. KPI row: `objective.total`, `derived.total_ship`, `derived.end_backlog`, `derived.primary_bottleneck`
2. Timeseries: demand vs ship vs backlog
3. Bottleneck table: `derived.bottleneck_by_period`
4. Constraint table: `constraints` (from `report_data.json`)

**Definition of done:** the dashboard tells the story without any skill support.

---

### Step 5 — Optional: `desk view` (30 min)
1. Add `desk view out/<run_id>` that:
   - validates `view_spec.json` (basic schema check)
   - starts `viz/` dev server or serves a static build
   - opens a browser

**Definition of done:** one command launches the demo UI.

---

## 3) Acceptance Criteria (Demo-Ready)

- `desk run` produces: `instance.json`, `results.json`, `summary.json`, `report_data.json`, `manifest.json`, `evidence/*.jsonl`.
- `viz/` loads `report_data.json` and renders a default view spec.
- KPI and chart values match evidence.
- Everything runs locally, no backend.

---

## 4) Deliverables to Commit

- `src/terminal/report_data.py` (new)
- `src/terminal/manifest.py` (new)
- `src/terminal/cli.py` updates
- `viz/` app with catalog + renderer
- `viz/default_view_spec.json` (or example `view_spec.json` in `out/`)

---

## 5) Notes for Codex

- Prefer deletion over addition in kernel code.
- Do not introduce new frameworks in `src/terminal/`.
- Use `uv` for any Python deps (if needed).
- Keep all non-kernel UI work isolated to `viz/`.

