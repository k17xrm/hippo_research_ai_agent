"""Evaluate Planner coverage and validated query handoff with explicit review overlays."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import time

from pydantic import BaseModel, ConfigDict, StrictBool

from config.settings import Settings
from evaluation.gold import load_gold_cases
from evaluation.metrics import validate_output, validate_raw_output
from evaluation.runner import load_runs
from llm.search import OllamaSearchQueryGenerator
from schemas.research import ResearchPlan
from schemas.search import SearchQueryPlan


class DomainVerdict(BaseModel):
    model_config = ConfigDict(extra='forbid')
    domain_id: str
    task_ids: list[str]
    evidence: str


class TaskVerdict(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_id: str
    concrete_question: StrictBool
    query_aligned: StrictBool
    supporting_query: str
    evidence: str


class PlanReview(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: str
    case_id: str
    reviewer: str
    domains: list[DomainVerdict]
    tasks: list[TaskVerdict]


def digest(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


async def capture_queries(runs_path: Path, output: Path) -> None:
    """Call the application's actual query generator, preserving every attempt."""
    settings = Settings.from_env()
    with output.open('x', encoding='utf-8') as handle:
        for run in load_runs(runs_path):
            generator = OllamaSearchQueryGenerator(settings)
            query_plan, error = None, None
            started = time.perf_counter()
            try:
                if not run.success or run.plan is None:
                    raise ValueError('Planner did not return a valid plan.')
                query_plan = await generator.generate(ResearchPlan.model_validate(run.plan))
                if {entry.task_id for entry in query_plan.tasks} != {task['id'] for task in run.plan['tasks']}:
                    raise ValueError('Query task IDs differ from the Planner output.')
            except Exception as exc:
                error = f'{type(exc).__name__}: {exc}'
            row = {
                'run_id': run.run_id, 'case_id': run.case_id,
                'plan_sha256': digest(run.plan) if run.plan else None,
                'query_plan': query_plan.model_dump(mode='json') if query_plan else None,
                'error': error, 'latency_ms': (time.perf_counter() - started) * 1000,
                'calls': [asdict(call) for call in generator.call_history],
            }
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
            handle.flush()
            print(run.case_id, 'queries ready' if query_plan else error, flush=True)


def index_rows(rows: list[dict], label: str) -> dict[str, dict]:
    indexed = {row['run_id']: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError(f'Duplicate run IDs in {label}.')
    return indexed


def build_handoff_report(runs_path: Path, queries_path: Path, reviews_path: Path) -> dict:
    runs = load_runs(runs_path)
    if not runs or len({run.run_id for run in runs}) != len(runs):
        raise ValueError('Runs must be nonempty and have unique IDs.')
    queries = index_rows([json.loads(line) for line in queries_path.read_text().splitlines() if line.strip()], 'queries')
    reviews = index_rows([PlanReview.model_validate(row).model_dump() for row in json.loads(reviews_path.read_text())], 'reviews')
    run_ids = {run.run_id for run in runs}
    if set(queries) != run_ids or set(reviews) != run_ids:
        raise ValueError('Queries and reviews must cover every run exactly once.')
    cases = {case.case_id: case for case in load_gold_cases()}
    details = []
    for run in runs:
        case, query, review = cases[run.case_id], queries[run.run_id], reviews[run.run_id]
        if query['case_id'] != run.case_id or review['case_id'] != run.case_id:
            raise ValueError('Case IDs do not match the run.')
        if query['plan_sha256'] != (digest(run.plan) if run.plan else None):
            raise ValueError('Queries belong to a different Planner output.')
        tasks = run.plan['tasks'] if run.success and run.plan else []
        task_ids = {task['id'] for task in tasks}
        domain_ids = {domain.id for domain in case.required_research_domains}
        domain_map = {item['domain_id']: item for item in review['domains']}
        task_map = {item['task_id']: item for item in review['tasks']}
        if len(domain_map) != len(review['domains']) or set(domain_map) != domain_ids:
            raise ValueError('Review must cover every required domain exactly once.')
        if len(task_map) != len(review['tasks']) or set(task_map) != task_ids:
            raise ValueError('Review must cover every generated task exactly once.')
        for item in review['domains']:
            if len(set(item['task_ids'])) != len(item['task_ids']) or not set(item['task_ids']) <= task_ids or not item['evidence'].strip():
                raise ValueError('Domain review has invalid task IDs or missing evidence.')
        valid_queries = {}
        if query['query_plan'] is not None:
            if query['error'] is not None:
                raise ValueError('A failed query record cannot supply validated queries.')
            parsed = SearchQueryPlan.model_validate(query['query_plan'])
            valid_queries = {item.task_id: item.queries for item in parsed.tasks}
            if set(valid_queries) != task_ids:
                raise ValueError('Validated query plan does not cover the Planner tasks.')
        passed_tasks = []
        for item in review['tasks']:
            if not item['evidence'].strip():
                raise ValueError('Task review requires an explanation.')
            if item['query_aligned'] and item['supporting_query'] not in valid_queries.get(item['task_id'], []):
                raise ValueError('Supporting query must be an actual validated query for this task.')
            if item['concrete_question'] and item['query_aligned']:
                passed_tasks.append(item['task_id'])
        matched = [item['domain_id'] for item in review['domains'] if item['task_ids']]
        details.append({
            'run_id': run.run_id, 'case_id': run.case_id, 'topic': case.research_topic,
            'gold_status': case.gold_status.value, 'reviewer': review['reviewer'],
            'covered_domains': len(matched), 'required_domains': len(domain_ids),
            'coverage': len(matched) / len(domain_ids),
            'executable_tasks': len(passed_tasks), 'task_count': len(tasks),
            'executability': len(passed_tasks) / len(tasks) if tasks else 0.0,
            'missed_domain_ids': sorted(domain_ids - set(matched)),
            'nonexecutable_task_ids': sorted(task_ids - set(passed_tasks)),
            'plan_valid': validate_output(run.plan)['valid'] if run.success else False,
            'raw_output_validity': validate_raw_output(run.raw_response),
            'planner_latency_ms': run.latency_ms, 'query_latency_ms': query['latency_ms'],
            'query_error': query['error'], 'review': review,
        })
    # Average repeats within a question before averaging across questions.
    case_scores = []
    for case_id in dict.fromkeys(run.case_id for run in runs):
        rows = [row for row in details if row['case_id'] == case_id]
        case_scores.append({
            'case_id': case_id, 'run_count': len(rows),
            'coverage': sum(row['coverage'] for row in rows) / len(rows),
            'executability': sum(row['executability'] for row in rows) / len(rows),
        })
    coverage = sum(row['coverage'] for row in case_scores) / len(case_scores)
    executability = sum(row['executability'] for row in case_scores) / len(case_scores)
    return {
        'status': 'provisional_review', 'confirmed_pass': None,
        'coverage_threshold': 0.9, 'executability_threshold': 0.9,
        'macro_coverage': coverage, 'macro_executability': executability,
        'proposed_thresholds_met': coverage >= 0.9 and executability >= 0.9,
        'case_scores': case_scores, 'runs': details,
        'note': 'Semantic verdicts are review overlays. These scores do not certify human-reviewed performance.',
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    capture = sub.add_parser('queries')
    capture.add_argument('runs', type=Path)
    capture.add_argument('output', type=Path)
    report = sub.add_parser('report')
    report.add_argument('runs', type=Path)
    report.add_argument('queries', type=Path)
    report.add_argument('reviews', type=Path)
    report.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.command == 'queries':
        asyncio.run(capture_queries(args.runs, args.output))
    else:
        result = build_handoff_report(args.runs, args.queries, args.reviews)
        with args.output.open('x', encoding='utf-8') as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write('\n')


if __name__ == '__main__':
    main()
