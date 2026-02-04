from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from terminal.catalog import patchable_paths
from terminal.patches import apply_ops
from terminal.schema import Book, Scenario


def validate_book_payload(
    book_payload: Dict[str, Any],
    scenario_payload: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    try:
        base_book = Book.model_validate(book_payload)
    except ValidationError as exc:
        return exc.errors()

    if not scenario_payload:
        return []

    errors: List[Dict[str, Any]] = []
    try:
        scenario = Scenario(**scenario_payload)
    except ValidationError as exc:
        return exc.errors()

    allowed = set(patchable_paths(base_book))
    for idx, op in enumerate(scenario.ops):
        if op.path not in allowed:
            errors.append(
                {
                    "loc": ["scenario", "ops", idx, "path"],
                    "msg": f"path not in patchable_paths: {op.path}",
                    "type": "value_error",
                }
            )

    if errors:
        return errors

    try:
        patched = apply_ops(base_book.model_dump(), scenario.ops)
    except Exception as exc:
        return [
            {
                "loc": ["scenario", "ops"],
                "msg": str(exc),
                "type": "value_error",
            }
        ]

    try:
        Book.model_validate(patched)
    except ValidationError as exc:
        errors.extend(exc.errors())

    return errors
