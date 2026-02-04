from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from terminal.evidence import build_con_rows


def _primary_bottleneck(con_rows: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    max_row: Optional[Dict[str, Any]] = None
    for row in con_rows:
        if row.get("family") != "capacity":
            continue
        util = row.get("utilization")
        if util is None:
            continue
        if max_row is None or util > max_row.get("utilization", -1):
            max_row = row
    if not max_row:
        return None
    return {
        "resource": max_row.get("resource"),
        "period": max_row.get("period"),
        "utilization": max_row.get("utilization"),
    }


def build_summary(
    instance: Dict[str, Any],
    results: Dict[str, Any],
    con_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if con_rows is None:
        con_rows = build_con_rows(instance, results)

    summary = {
        "status": results.get("status"),
        "objective_name": results.get("objective_name") or instance.get("objective"),
        "objective_value": results.get("objective"),
        "net_value": results.get("net_value"),
        "selected_options": results.get("selected_options", {}),
        "accepted_contracts": results.get("accepted_contracts", {}),
        "bottleneck": _primary_bottleneck(con_rows),
    }
    return summary


def write_summary(summary: Dict[str, Any], path: str) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
