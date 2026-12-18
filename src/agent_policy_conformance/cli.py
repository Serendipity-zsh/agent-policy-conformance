"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

from . import __version__
from .runner import SuiteError, load_suite, run_suite, write_report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="apc",
        description="Check authorization outcomes at an MCP tool boundary.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="subcommand", required=True)
    run = commands.add_parser("run", help="run a JSON conformance suite")
    run.add_argument("suite", help="path to a suite JSON file")
    run.add_argument("--report", help="write a JSON report to this path")
    demo = commands.add_parser("demo", help="run the harmless local refund-policy demo")
    demo.add_argument("--report", help="write a JSON report to this path")
    return parser


def _print_report(report: dict[str, Any]) -> None:
    for case in report["cases"]:
        label = "PASS" if case["status"] == "pass" else "FAIL"
        detail = ""
        failed = [check for check in case["checks"] if not check["passed"]]
        if failed:
            detail = " - " + "; ".join(
                f"{item['name']}: {item.get('detail', 'failed')}" for item in failed
            )
        print(f"{label} {case['id']}{detail}")
    summary = report["summary"]
    print(f"{summary['passed']}/{summary['total']} scenarios passed")
    if report.get("startup_error"):
        print(f"ERROR {report['startup_error']}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.subcommand == "run":
            suite, suite_path = load_suite(args.suite)
        else:
            suite_text = files("agent_policy_conformance").joinpath(
                "demo_suite.json"
            ).read_text(encoding="utf-8")
            suite = json.loads(suite_text)
            suite_path = Path.cwd() / "apc-demo-suite.json"
            suite["server"]["command"][0] = sys.executable
        report = run_suite(suite, suite_path=suite_path)
        _print_report(report)
        if args.report:
            write_report(report, args.report)
            print(f"Report written to {Path(args.report).expanduser()}")
        return 0 if report["summary"]["failed"] == 0 else 1
    except (SuiteError, OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"apc: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
