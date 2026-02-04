from __future__ import annotations

import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def _write_jsonl(path: str, rows: Iterable[Dict[str, Any]]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True))
            handle.write("\n")


def _normalize_key(value: Any) -> Any:
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return value


def _row_key(row: Dict[str, Any], fields: Iterable[str]) -> Tuple[Any, ...]:
    return tuple(_normalize_key(row.get(field)) for field in fields)


def _delta_value(current: Any, baseline: Any) -> Optional[float]:
    if current is None and baseline is None:
        return None
    current_value = float(current) if current not in (None, "") else 0.0
    baseline_value = float(baseline) if baseline not in (None, "") else 0.0
    return current_value - baseline_value


def _diff_rows(
    current_rows: List[Dict[str, Any]],
    baseline_rows: List[Dict[str, Any]],
    key_fields: List[str],
    numeric_fields: List[str],
) -> List[Dict[str, Any]]:
    current_index = {_row_key(row, key_fields): row for row in current_rows}
    baseline_index = {_row_key(row, key_fields): row for row in baseline_rows}
    all_keys = sorted(set(current_index.keys()) | set(baseline_index.keys()), key=str)

    diff_rows: List[Dict[str, Any]] = []
    for key in all_keys:
        current = current_index.get(key)
        baseline = baseline_index.get(key)
        if current is None and baseline is None:
            continue
        row = dict(current or baseline)
        for field in numeric_fields:
            row[field] = _delta_value(
                current.get(field) if current else None,
                baseline.get(field) if baseline else None,
            )
        diff_rows.append(row)
    return diff_rows


def write_diffs(run_dir: str, baseline_dir: str) -> None:
    current_evidence = os.path.join(run_dir, "evidence")
    baseline_evidence = os.path.join(baseline_dir, "evidence")
    diff_dir = os.path.join(run_dir, "diff")
    os.makedirs(diff_dir, exist_ok=True)

    for filename in ("con_rows", "obj_terms", "var_values"):
        current_path = os.path.join(current_evidence, f"{filename}.jsonl")
        baseline_path = os.path.join(baseline_evidence, f"{filename}.jsonl")
        if not os.path.exists(current_path):
            raise FileNotFoundError(f"Missing evidence file: {current_path}")
        if not os.path.exists(baseline_path):
            raise FileNotFoundError(f"Missing baseline evidence file: {baseline_path}")

        current_rows = _read_jsonl(current_path)
        baseline_rows = _read_jsonl(baseline_path)

        if filename == "var_values":
            key_fields = ["var", "contract", "option", "t", "period"]
            numeric_fields = ["value"]
        elif filename == "con_rows":
            key_fields = ["family", "resource", "t", "period"]
            numeric_fields = ["lhs", "rhs", "slack", "utilization"]
        else:
            key_fields = ["term", "keys", "var"]
            numeric_fields = ["coef", "value", "contribution"]

        diff_rows = _diff_rows(current_rows, baseline_rows, key_fields, numeric_fields)
        out_path = os.path.join(diff_dir, f"{filename}.delta.jsonl")
        _write_jsonl(out_path, diff_rows)
