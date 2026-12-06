"""Command line entry point: run baseline or render saved records without a model."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from evaluation.reporting import build_report, write_reports
from evaluation.runner import execute_baseline


def main() -> None:
    parser = argparse.ArgumentParser(description="Planner baseline evaluation")
    subparsers = parser.add_subparsers(dest="command", required=True)
    run = subparsers.add_parser("run", help="Call the unchanged live Planner and append JSONL records")
    run.add_argument("--runs", type=Path, default=Path("evaluation/results/baseline_runs.jsonl"))
    run.add_argument("--repeats", type=int, default=3)
    run.add_argument("--limit", type=int, default=None, help="Limit cases for a connectivity smoke test")
    run.add_argument("--case-ids", nargs="+", help="Fixed, ordered case IDs; cannot be combined with --limit")
    report = subparsers.add_parser("report", help="Evaluate saved records; no model call")
    report.add_argument("--runs", type=Path, default=Path("evaluation/results/baseline_runs.jsonl"))
    report.add_argument("--output-dir", type=Path, default=Path("evaluation/results/latest"))
    report.add_argument("--reviews-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.command == "run":
        asyncio.run(execute_baseline(args.runs, args.repeats, args.limit, case_ids=args.case_ids))
    else:
        write_reports(build_report(args.runs, args.reviews_dir), args.output_dir)


if __name__ == "__main__":
    main()
