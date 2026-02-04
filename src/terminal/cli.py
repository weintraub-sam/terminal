from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict

from terminal.compiler import compile_book, load_book, write_instance
from terminal.schema import Book
from terminal.solver import solve_instance, write_results

DEFAULT_INSTANCE_PATH = "out/instance.json"
DEFAULT_RESULTS_PATH = "out/results.json"


def _ensure_parent_dir(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def _load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def cmd_validate(args: argparse.Namespace) -> int:
    payload = load_book(args.book)
    Book.model_validate(payload)
    print(f"Validated {args.book}")
    return 0


def cmd_compile(args: argparse.Namespace) -> int:
    result = compile_book(args.book, args.scenario)
    output = args.out or DEFAULT_INSTANCE_PATH
    _ensure_parent_dir(output)
    write_instance(result.instance, output)
    print(f"Wrote {output}")
    return 0


def cmd_solve(args: argparse.Namespace) -> int:
    instance = _load_json(args.instance)
    results = solve_instance(instance)
    output = args.out or DEFAULT_RESULTS_PATH
    _ensure_parent_dir(output)
    write_results(results, output)
    print(f"Wrote {output}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    result = compile_book(args.book, args.scenario)
    instance_output = os.path.join(args.out_dir, "instance.json")
    results_output = os.path.join(args.out_dir, "results.json")
    _ensure_parent_dir(instance_output)
    _ensure_parent_dir(results_output)

    write_instance(result.instance, instance_output)
    results = solve_instance(result.instance)
    write_results(results, results_output)

    print(f"Wrote {instance_output}")
    print(f"Wrote {results_output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="desk")
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="Validate a book YAML file")
    validate.add_argument("book", help="Path to book YAML")
    validate.set_defaults(func=cmd_validate)

    compile_cmd = sub.add_parser("compile", help="Compile book + scenario to instance")
    compile_cmd.add_argument("book", help="Path to book YAML")
    compile_cmd.add_argument("--scenario", help="Path to scenario YAML")
    compile_cmd.add_argument("--out", help="Output instance JSON path")
    compile_cmd.set_defaults(func=cmd_compile)

    solve = sub.add_parser("solve", help="Solve an instance JSON")
    solve.add_argument("instance", help="Path to instance JSON")
    solve.add_argument("--out", help="Output results JSON path")
    solve.set_defaults(func=cmd_solve)

    run = sub.add_parser("run", help="Compile and solve in one step")
    run.add_argument("book", help="Path to book YAML")
    run.add_argument("--scenario", help="Path to scenario YAML")
    run.add_argument("--out-dir", default="out", help="Output directory")
    run.set_defaults(func=cmd_run)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
