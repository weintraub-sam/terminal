from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict, List

from terminal.compiler import compile_book, load_book, write_instance
from terminal.explain import build_explain, write_explain
from terminal.schema import Book
from terminal.solver import solve_instance, write_results

DEFAULT_INSTANCE_PATH = "out/instance.json"
DEFAULT_RESULTS_PATH = "out/results.json"
DEFAULT_EXPLAIN_PATH = "out/explain.json"
QUESTION_CARROLLTON_TIMING = "carrollton-timing"
CARROLLTON_SCENARIOS = [
    "scenarios/carrollton_1w.yaml",
    "scenarios/carrollton_1m.yaml",
    "scenarios/carrollton_6m.yaml",
]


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


def cmd_explain(args: argparse.Namespace) -> int:
    instance = _load_json(args.instance)
    results = _load_json(args.results)
    explain = build_explain(instance, results)
    output = args.out or DEFAULT_EXPLAIN_PATH
    _ensure_parent_dir(output)
    write_explain(explain, output)
    print(f"Wrote {output}")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    instance = _load_json(args.instance)
    manifest = instance.get("manifest", {})
    options = instance.get("options", {})
    resources = instance.get("resources", {})

    print(f"Scenario: {instance.get('scenario_id')}")
    print(f"Risk mode: {instance.get('risk_mode')}")
    print(f"Objective: {manifest.get('objective')} ({manifest.get('objective_definition')})")
    print(f"Quarters: {len(instance.get('quarters', []))} -> {instance.get('quarters')}")
    print(f"Book: {manifest.get('book_path')}")
    print(f"Scenario file: {manifest.get('scenario_path')}")

    resource_lines = []
    for resource_id, resource in resources.items():
        kind = resource.get("kind")
        name = resource.get("name")
        label = f"{resource_id} ({kind})"
        if name:
            label = f"{label} - {name}"
        resource_lines.append(label)
    if resource_lines:
        print("Resources:")
        for line in resource_lines:
            print(f"  - {line}")

    contract_lines = []
    for contract_id, contract in instance.get("demand", {}).items():
        enabled = contract.get("enabled", True)
        status = "enabled" if enabled else "disabled"
        contract_lines.append(f"{contract_id} ({status})")
    if contract_lines:
        print("Contracts:")
        for line in contract_lines:
            print(f"  - {line}")

    group_map: Dict[str, Dict[str, Any]] = {}
    for option_id, option in options.items():
        group = option.get("exclusive_group")
        if not group:
            continue
        entry = group_map.setdefault(group, {"options": [], "window": None})
        entry["options"].append(option_id)
        window = option.get("exclusive_window")
        if window:
            entry["window"] = window

    if group_map:
        print("Exclusive groups:")
        for group, data in group_map.items():
            window = data.get("window")
            window_label = ""
            if window:
                window_label = f" window {window.get('start')}..{window.get('end')} (ignored)"
            print(f"  - {group}{window_label}: {', '.join(sorted(data['options']))}")

    assumptions = manifest.get("assumptions", [])
    if assumptions:
        print("Assumptions:")
        for item in assumptions:
            print(f"  - {item}")

    return 0


def _write_question_outputs(
    instance: Dict[str, Any],
    results: Dict[str, Any],
    explain: Dict[str, Any],
    out_dir: str,
    suffix: str,
) -> Dict[str, str]:
    paths = {
        "instance": os.path.join(out_dir, f"instance_{suffix}.json"),
        "results": os.path.join(out_dir, f"results_{suffix}.json"),
        "explain": os.path.join(out_dir, f"explain_{suffix}.json"),
    }
    for path in paths.values():
        _ensure_parent_dir(path)
    write_instance(instance, paths["instance"])
    write_results(results, paths["results"])
    write_explain(explain, paths["explain"])
    return paths


def cmd_question(args: argparse.Namespace) -> int:
    name = args.name
    out_dir = args.out_dir
    book_path = args.book

    if name != QUESTION_CARROLLTON_TIMING:
        raise ValueError(f"Unknown question: {name}")

    summary: List[Dict[str, Any]] = []
    for scenario_path in CARROLLTON_SCENARIOS:
        result = compile_book(book_path, scenario_path)
        instance = result.instance
        results = solve_instance(instance)
        explain = build_explain(instance, results)
        scenario_id = instance.get("scenario_id", "unknown")
        _write_question_outputs(instance, results, explain, out_dir, scenario_id)

        total_ship = sum(results.get("ship", []))
        ending_backlog = results.get("backlog", [0])[-1] if results.get("backlog") else 0.0
        summary.append(
            {
                "scenario_id": scenario_id,
                "risk_mode": instance.get("risk_mode"),
                "objective": instance.get("objective"),
                "total_ship": total_ship,
                "ending_backlog": ending_backlog,
                "selected_options": results.get("selected_options", {}),
                "binding_resources": explain.get("binding_resources", {}),
            }
        )

    summary_path = os.path.join(out_dir, "q_carrollton_timing.json")
    _ensure_parent_dir(summary_path)
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)

    print("carrollton-timing summary:")
    for row in summary:
        print(
            f"  - {row['scenario_id']}: ship={row['total_ship']:.0f} "
            f"backlog_end={row['ending_backlog']:.0f} "
            f"selected={row['selected_options']}"
        )
    print(f"Wrote {summary_path}")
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

    explain = sub.add_parser("explain", help="Generate explain JSON")
    explain.add_argument("instance", help="Path to instance JSON")
    explain.add_argument("results", help="Path to results JSON")
    explain.add_argument("--out", help="Output explain JSON path")
    explain.set_defaults(func=cmd_explain)

    inspect = sub.add_parser("inspect", help="Inspect an instance JSON")
    inspect.add_argument("instance", help="Path to instance JSON")
    inspect.set_defaults(func=cmd_inspect)

    question = sub.add_parser("q", help="Run a predefined question")
    question.add_argument("name", help="Question name (e.g., carrollton-timing)")
    question.add_argument("--book", default="book/base.yaml", help="Path to book YAML")
    question.add_argument("--out-dir", default="out", help="Output directory")
    question.set_defaults(func=cmd_question)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
