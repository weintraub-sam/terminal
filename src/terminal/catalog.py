from __future__ import annotations

from typing import Any, Dict, List

from terminal.schema import Book

OBJECTIVE_ENUM = ["max_ship", "min_cum_backlog", "max_revenue"]
RESOURCE_KIND_ENUM = ["component", "constraint", "budget", "stock"]
OP_ENUM = ["replace", "shift"]


def patchable_paths(book: Book) -> List[str]:
    paths: List[str] = ["objective"]

    for resource_id in sorted(book.resources.keys()):
        paths.append(f"resources[{resource_id}].availability")
        paths.append(f"resources[{resource_id}].unit_cost")

    for contract_id in sorted(book.demand.keys()):
        paths.append(f"demand[{contract_id}].units")
        paths.append(f"demand[{contract_id}].unit_revenue")
        paths.append(f"demand[{contract_id}].late_penalty")
        paths.append(f"demand[{contract_id}].selectable")

    for option_id in sorted(book.options.keys()):
        paths.append(f"options[{option_id}].enabled")
        paths.append(f"options[{option_id}].must_select")
        paths.append(f"options[{option_id}].earliest_start")
        paths.append(f"options[{option_id}].latest_start")
        option = book.options[option_id]
        for resource_id in sorted(option.deltas.keys()):
            paths.append(f"options[{option_id}].deltas[{resource_id}]")

    return paths


def build_catalog(book: Book) -> Dict[str, Any]:
    exclusive_groups = sorted(
        {option.exclusive_group for option in book.options.values() if option.exclusive_group}
    )
    return {
        "objective_enum": OBJECTIVE_ENUM,
        "resource_kind_enum": RESOURCE_KIND_ENUM,
        "op_enum": OP_ENUM,
        "periods": list(book.periods),
        "horizon": len(book.periods),
        "ids": {
            "resources": sorted(book.resources.keys()),
            "demand": sorted(book.demand.keys()),
            "options": sorted(book.options.keys()),
            "exclusive_groups": exclusive_groups,
        },
        "patchable_paths": patchable_paths(book),
    }
