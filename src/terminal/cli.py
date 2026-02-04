from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict

from terminal.catalog import build_catalog
from terminal.compiler import compile_book, load_book, load_scenario, write_instance
from terminal.diff import write_diffs
from terminal.evidence import write_evidence
from terminal.report import (
    build_report_data,
    build_report_view,
    load_run,
    load_runs_manifest,
    write_report_data_json,
    write_report_html,
    write_report_view_json,
)
from terminal.schema import Book
from terminal.solver import solve_instance, write_results
from terminal.summary import build_summary, write_summary
from terminal.validation import validate_book_payload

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
    errors = []
    try:
        payload = load_book(args.book)
    except Exception as exc:
        errors = [{"loc": ["book"], "msg": str(exc), "type": "value_error"}]
        payload = None

    scenario_payload = None
    if not errors:
        try:
            scenario_payload = load_scenario(args.scenario)
        except Exception as exc:
            errors = [{"loc": ["scenario"], "msg": str(exc), "type": "value_error"}]

    if not errors and payload is not None:
        errors = validate_book_payload(payload, scenario_payload)
    if args.json:
        output = {"ok": not errors}
        if errors:
            output["errors"] = errors
        print(json.dumps(output, indent=2, sort_keys=True))
        return 0 if not errors else 1
    if errors:
        print("Validation failed")
        print(json.dumps(errors, indent=2, sort_keys=True))
        return 1
    print(f"Validated {args.book}")
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    payload = load_book(args.book)
    book = Book.model_validate(payload)
    catalog = build_catalog(book)
    print(json.dumps(catalog, indent=2, sort_keys=True))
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


def _write_report_assets(out_dir: str, instance: Dict[str, Any], results: Dict[str, Any]) -> None:
    report_data = build_report_data(instance, results)
    data_path = os.path.join(out_dir, "report_data.json")
    view_path = os.path.join(out_dir, "report_view.json")
    html_path = os.path.join(out_dir, "report.html")
    title = instance.get("scenario_id") or os.path.basename(os.path.normpath(out_dir)) or "Scenario"

    write_report_data_json(report_data, data_path)
    view_spec = build_report_view(title)
    write_report_view_json(view_path, view_spec=view_spec, title=title)
    runs_manifest = load_runs_manifest(os.path.join(out_dir, "runs.json"), out_dir)
    write_report_html(
        html_path,
        title=title,
        report_data=report_data,
        view_spec=view_spec,
        runs_manifest=runs_manifest,
    )

    print(f"Wrote {data_path}")
    print(f"Wrote {view_path}")
    print(f"Wrote {html_path}")


def cmd_run(args: argparse.Namespace) -> int:
    result = compile_book(args.book, args.scenario)
    instance_output = os.path.join(args.out_dir, "instance.json")
    results_output = os.path.join(args.out_dir, "results.json")
    summary_output = os.path.join(args.out_dir, "summary.json")
    _ensure_parent_dir(instance_output)
    _ensure_parent_dir(results_output)
    _ensure_parent_dir(summary_output)

    write_instance(result.instance, instance_output)
    results = solve_instance(result.instance)
    write_results(results, results_output)

    print(f"Wrote {instance_output}")
    print(f"Wrote {results_output}")

    evidence_payload = write_evidence(args.out_dir, result.instance, results)
    summary = build_summary(result.instance, results, evidence_payload.get("con_rows"))
    write_summary(summary, summary_output)
    print(f"Wrote {summary_output}")

    if args.baseline:
        write_diffs(args.out_dir, args.baseline)

    if args.report:
        _write_report_assets(args.out_dir, result.instance, results)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    instance, results, instance_path, results_path = load_run(
        run_dir=args.run_dir, instance_path=args.instance, results_path=args.results
    )

    out_dir = args.out_dir
    if not out_dir:
        if args.run_dir:
            out_dir = args.run_dir
        else:
            out_dir = os.path.dirname(instance_path) or "."

    _write_report_assets(out_dir, instance, results)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="desk")
    sub = parser.add_subparsers(dest="command", required=True)

    catalog = sub.add_parser("catalog", help="Inspect catalog metadata for a book")
    catalog.add_argument("book", help="Path to book YAML")
    catalog.add_argument("--json", action="store_true", help="Emit catalog as JSON")
    catalog.set_defaults(func=cmd_catalog)

    validate = sub.add_parser("validate", help="Validate a book YAML file")
    validate.add_argument("book", help="Path to book YAML")
    validate.add_argument("--scenario", help="Path to scenario YAML")
    validate.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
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
    run.add_argument("--baseline", help="Baseline run directory for diffs")
    run.add_argument(
        "--report",
        action="store_true",
        help="Write report_data.json, report_view.json, and report.html",
    )
    run.set_defaults(func=cmd_run)

    report = sub.add_parser("report", help="Generate report assets from a run")
    report.add_argument("run_dir", nargs="?", help="Run directory containing instance.json/results.json")
    report.add_argument("--instance", help="Path to instance.json")
    report.add_argument("--results", help="Path to results.json")
    report.add_argument("--out-dir", help="Output directory (defaults to run_dir)")
    report.set_defaults(func=cmd_report)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
