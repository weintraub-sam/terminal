from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, List

import yaml

from terminal.schema import PatchOp


def load_yaml(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _parse_path(path: str) -> List[str]:
    tokens: List[str] = []
    buffer: List[str] = []
    index = 0
    while index < len(path):
        char = path[index]
        if char == ".":
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            index += 1
            continue
        if char == "[":
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            end = path.find("]", index)
            if end == -1:
                raise ValueError(f"Unclosed bracket in path: {path}")
            tokens.append(path[index + 1 : end])
            index = end + 1
            if index < len(path) and path[index] == ".":
                index += 1
            continue
        buffer.append(char)
        index += 1
    if buffer:
        tokens.append("".join(buffer))
    return tokens


def _resolve_path(data: Any, tokens: List[str]) -> tuple[Any, str]:
    current = data
    for token in tokens[:-1]:
        if isinstance(current, list):
            try:
                idx = int(token)
            except ValueError as exc:
                raise KeyError(f"Expected list index but got {token}") from exc
            try:
                current = current[idx]
            except IndexError as exc:
                raise KeyError(f"Index {idx} out of range in path") from exc
        elif isinstance(current, dict):
            if token not in current:
                raise KeyError(f"Missing key {token} in path")
            current = current[token]
        else:
            raise KeyError(f"Cannot traverse into non-container at {token}")
    return current, tokens[-1]


def _apply_replace(container: Any, key: str, value: Any) -> None:
    if isinstance(container, list):
        idx = int(key)
        container[idx] = value
        return
    if isinstance(container, dict):
        container[key] = value
        return
    raise KeyError("Replace target is not indexable")


def _apply_multiply(container: Any, key: str, value: float) -> None:
    if isinstance(container, dict):
        target = container[key]
    else:
        target = container[int(key)]
    if isinstance(target, list):
        _apply_replace(container, key, [item * value for item in target])
        return
    if isinstance(target, (int, float)):
        _apply_replace(container, key, target * value)
        return
    raise ValueError("Multiply op only supports numeric or list values.")


def _apply_shift(container: Any, key: str, offset: int) -> None:
    target = container[key] if isinstance(container, dict) else container[int(key)]
    if not isinstance(target, list):
        raise ValueError("Shift op only supports list values.")
    if offset == 0:
        return
    if offset > 0:
        shifted = [0.0] * offset + target
    else:
        shifted = target[abs(offset) :]
    _apply_replace(container, key, shifted)


def apply_ops(data: Dict[str, Any], ops: Iterable[PatchOp | Dict[str, Any]]) -> Dict[str, Any]:
    patched = copy.deepcopy(data)
    for raw_op in ops:
        op = raw_op if isinstance(raw_op, PatchOp) else PatchOp(**raw_op)
        tokens = _parse_path(op.path)
        container, key = _resolve_path(patched, tokens)
        if op.op == "replace":
            _apply_replace(container, key, op.value)
        elif op.op == "multiply":
            _apply_multiply(container, key, float(op.value))
        elif op.op == "shift":
            _apply_shift(container, key, int(op.value))
        else:
            raise ValueError(f"Unsupported patch op: {op.op}")
    return patched
