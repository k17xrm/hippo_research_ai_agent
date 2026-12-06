import json

import pytest

from evaluation.gold import load_gold_cases
from evaluation.models import PlannerRun
from evaluation.planner_handoff import build_handoff_report, digest


@pytest.fixture
def handoff_files(tmp_path):
    case = load_gold_cases()[0]
    plan = {
        'original_query': case.research_topic, 'research_goal': 'Compare published methods.',
        'tasks': [{'id': f'T{i}', 'title': domain.name, 'objective': domain.description}
                  for i, domain in enumerate(case.required_research_domains)],
    }
    run = PlannerRun(case_id=case.case_id, repeat_index=1, success=True, plan=plan,
                     model_provider='ollama', model_id='test', prompt_sha256='test', prompt_path='test')
    query = {
        'run_id': run.run_id, 'case_id': case.case_id, 'plan_sha256': digest(plan),
        'query_plan': {'subject_terms': ['medical imaging'], 'tasks': [
            {'task_id': task['id'], 'queries': [f"medical imaging {task['id']} evaluation"]}
            for task in plan['tasks']
        ]}, 'error': None, 'latency_ms': 1,
    }
    review = {
        'run_id': run.run_id, 'case_id': case.case_id, 'reviewer': 'assistant',
        'domains': [{'domain_id': domain.id, 'task_ids': [task['id']], 'evidence': 'Objective covers this facet.'}
                    for domain, task in zip(case.required_research_domains, plan['tasks'])],
        'tasks': [{'task_id': task['id'], 'concrete_question': True, 'query_aligned': True,
                   'supporting_query': query['query_plan']['tasks'][i]['queries'][0],
                   'evidence': 'Actual query preserves the task focus.'}
                  for i, task in enumerate(plan['tasks'])],
    }
    runs_path, queries_path, reviews_path = [tmp_path / name for name in ('runs.jsonl', 'queries.jsonl', 'reviews.json')]
    runs_path.write_text(run.model_dump_json() + '\n')

    def write():
        queries_path.write_text(json.dumps(query) + '\n')
        reviews_path.write_text(json.dumps([review]))

    return runs_path, queries_path, reviews_path, query, review, write


def test_complete_handoff_reports_provisional_scores(handoff_files):
    runs, queries, reviews, _, _, write = handoff_files
    write()
    result = build_handoff_report(runs, queries, reviews)
    assert result['macro_coverage'] == 1
    assert result['macro_executability'] == 1
    assert result['proposed_thresholds_met'] is True
    assert result['confirmed_pass'] is None


@pytest.mark.parametrize('failure', ['missing_domain', 'unknown_task', 'stale_plan', 'invented_query', 'duplicate_domain'])
def test_incomplete_or_mismatched_reviews_cannot_produce_scores(handoff_files, failure):
    runs, queries, reviews, query, review, write = handoff_files
    if failure == 'missing_domain':
        review['domains'].pop()
    elif failure == 'unknown_task':
        review['domains'][0]['task_ids'] = ['invented']
    elif failure == 'stale_plan':
        query['plan_sha256'] = 'different plan'
    elif failure == 'invented_query':
        review['tasks'][0]['supporting_query'] = 'a query the generator never returned'
    else:
        review['domains'].append(review['domains'][0])
    write()
    with pytest.raises(ValueError):
        build_handoff_report(runs, queries, reviews)


def test_failed_query_generation_counts_every_task_as_nonexecutable(handoff_files):
    runs, queries, reviews, query, review, write = handoff_files
    query.update(query_plan=None, error='format validation failed')
    for task in review['tasks']:
        task.update(query_aligned=False, supporting_query='')
    write()
    result = build_handoff_report(runs, queries, reviews)
    assert result['macro_coverage'] == 1
    assert result['macro_executability'] == 0
    assert not result['proposed_thresholds_met']
