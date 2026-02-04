---
name: milp-explain-milp-run
description: Explain a MILP run with evidence from summary and evidence files.
---

# milp-explain-milp-run

Use this skill to explain a MILP run with evidence.

Workflow:
1. Read `summary.json` plus `evidence/*.jsonl` for the run.
2. Answer questions by citing specific evidence rows/keys (contract/resource, period, t).
3. Optionally write `out/<run_id>/explanation.md` with short evidence-backed bullets.
