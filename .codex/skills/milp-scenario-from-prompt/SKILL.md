---
name: milp-scenario-from-prompt
description: Translate a natural-language scenario into a compliant scenario YAML.
---

# milp-scenario-from-prompt

Use this skill to translate a natural-language scenario into a compliant scenario YAML.

Workflow:
1. Run `desk catalog book/base.yaml --json` and read `patchable_paths`.
2. Draft a scenario YAML with `scenario_id`, optional `objective`, and `ops`.
3. Only use `replace` or `shift` ops and only paths listed in `patchable_paths`.
4. Run `desk validate book/base.yaml --scenario <scenario.yaml> --json` until `ok` is `true`.
5. Keep ops minimal; never introduce new keys.
