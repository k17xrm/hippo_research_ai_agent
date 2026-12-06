import json
from pathlib import Path

import pytest

from evaluation.gold import load_gold_cases
from evaluation.metrics import domain_recall, redundancy_rate, task_validity, validate_output
from evaluation.models import CriterionVerdict, DomainReview, GoldStatus, PairReview, PlannerRun, TaskReview, Verdict
from evaluation.reporting import build_report, write_reports


def sample_plan() -> dict:
    return {
        "original_query": "battery topic",
        "research_goal": "Create a searchable plan.",
        "tasks": [
            {"id": "task-1", "title": "Thermal imaging", "objective": "Analyze thermal imaging features for early warning."},
            {"id": "task-2", "title": "Sensor time series", "objective": "Compare sensor data time series models."},
            {"id": "task-3", "title": "Fusion evaluation", "objective": "Evaluate multimodal fusion and warning lead time."},
        ],
    }


def test_gold_dataset_has_requested_difficulty_distribution() -> None:
    cases = load_gold_cases()
    assert len(cases) == 20
    assert sum(case.difficulty.value == "simple" for case in cases) == 5
    assert sum(case.difficulty.value == "medium" for case in cases) == 10
    assert sum(case.difficulty.value == "complex" for case in cases) == 5
    assert all(case.gold_status is GoldStatus.PROVISIONAL for case in cases)


def test_output_validation_rejects_duplicate_task_ids() -> None:
    plan = sample_plan()
    plan["tasks"][2]["id"] = "task-1"
    result = validate_output(plan)
    assert result["valid"] is False
    assert any("value_error" in error for error in result["errors"])


def test_domain_recall_is_not_numeric_for_provisional_gold() -> None:
    case = next(case for case in load_gold_cases() if case.case_id == "medium-01")
    result = domain_recall(case, "run-1", sample_plan(), [])
    assert result["recall"] is None
    assert result["status"] == "provisional_or_unreviewed"


def test_approved_and_fully_reviewed_domain_recall_is_computed() -> None:
    case = next(case for case in load_gold_cases() if case.case_id == "medium-01").model_copy(update={"gold_status": GoldStatus.APPROVED})
    reviews = [DomainReview(case_id=case.case_id, run_id="run-1", domain_id=domain.id, verdict=Verdict.MATCHED, reviewer="expert") for domain in case.required_research_domains]
    result = domain_recall(case, "run-1", sample_plan(), reviews)
    assert result["status"] == "confirmed"
    assert result["recall"] == 1.0


def test_redundancy_needs_pair_review() -> None:
    plan = sample_plan()
    before = redundancy_rate("case", "run", plan, [])
    assert before["rate"] is None
    reviews = [
        PairReview(case_id="case", run_id="run", task_id_a="task-1", task_id_b="task-2", verdict=Verdict.DISTINCT, reviewer="expert"),
        PairReview(case_id="case", run_id="run", task_id_a="task-1", task_id_b="task-3", verdict=Verdict.DUPLICATE, reviewer="expert"),
        PairReview(case_id="case", run_id="run", task_id_a="task-2", task_id_b="task-3", verdict=Verdict.DISTINCT, reviewer="expert"),
    ]
    reviewed = redundancy_rate("case", "run", plan, reviews)
    assert reviewed["status"] == "confirmed"
    assert reviewed["rate"] == 1 / 3


def test_task_validity_requires_human_review_and_uses_five_criteria() -> None:
    case = next(case for case in load_gold_cases() if case.case_id == "medium-01")
    assert task_validity(case, "run", sample_plan(), [])["score"] is None
    reviews = [
        TaskReview(
            case_id=case.case_id, run_id="run", task_id=task["id"], reviewer="expert",
            related_to_topic=CriterionVerdict.PASS,
            research_question_defined=CriterionVerdict.PASS,
            searchable=CriterionVerdict.PASS,
            keywords_or_scope_definable=CriterionVerdict.PASS,
            expected_output_and_done_condition=CriterionVerdict.FAIL,
        )
        for task in sample_plan()["tasks"]
    ]
    result = task_validity(case, "run", sample_plan(), reviews)
    assert result["status"] == "confirmed"
    assert result["score"] == pytest.approx(0.8)


def test_saved_runs_can_be_reported_without_a_model(tmp_path: Path) -> None:
    run = PlannerRun(case_id="medium-01", repeat_index=1, success=True, plan=sample_plan(), latency_ms=12.5, task_count=3, model_provider="sample", model_id="sample", prompt_sha256="x", prompt_path="sample")
    runs = tmp_path / "runs.jsonl"
    runs.write_text(run.model_dump_json() + "\n", encoding="utf-8")
    report = build_report(runs)
    output_dir = tmp_path / "report"
    write_reports(report, output_dir)
    assert report["summary"]["success_count"] == 1
    assert (output_dir / "report.json").exists()
    assert (output_dir / "report.csv").exists()
    assert (output_dir / "report.md").exists()
    assert json.loads((output_dir / "report.json").read_text(encoding="utf-8"))["summary"]["task_count"]["mean"] == 3.0
    assert "confirmed_task_validity" in report["summary"]


from collections import Counter

from evaluation.metrics import validate_raw_output
from evaluation.runner import execute_baseline
from llm.client import LLMCallRecord, LLMClient, LLMError


@pytest.mark.parametrize('verdict', [Verdict.NOT_ASSESSED, Verdict.DUPLICATE])
def test_domain_review_requires_real_verdicts_for_every_required_domain(verdict):
    case = load_gold_cases()[0].model_copy(update={'gold_status': GoldStatus.APPROVED})
    reviews = [DomainReview(case_id=case.case_id, run_id='r', domain_id=domain.id, verdict=Verdict.MATCHED, reviewer='expert') for domain in case.required_research_domains]
    reviews[0].verdict = verdict
    assert domain_recall(case, 'r', sample_plan(), reviews)['recall'] is None
    reviews[0].domain_id = 'unrelated-domain'
    assert domain_recall(case, 'r', sample_plan(), reviews)['status'] != 'confirmed'


def test_partial_scores_are_separate_and_not_in_confirmed_report(tmp_path):
    plan = sample_plan()
    runs = [PlannerRun(case_id='medium-01', repeat_index=1, success=True, plan=plan, model_provider='test', model_id='test', prompt_sha256='x', prompt_path='x') for _ in range(2)]
    path = tmp_path / 'runs.jsonl'
    path.write_text(''.join(run.model_dump_json() + '\n' for run in runs))
    reviews = tmp_path / 'reviews'
    reviews.mkdir()
    task_reviews = []
    for run, tasks in [(runs[0], plan['tasks']), (runs[1], plan['tasks'][:1])]:
        task_reviews += [TaskReview(case_id=run.case_id, run_id=run.run_id, task_id=task['id'], reviewer='expert', related_to_topic=CriterionVerdict.PASS, research_question_defined=CriterionVerdict.PASS, searchable=CriterionVerdict.PASS, keywords_or_scope_definable=CriterionVerdict.PASS, expected_output_and_done_condition=CriterionVerdict.FAIL if run is runs[0] else CriterionVerdict.PASS) for task in tasks]
    pairs = [('task-1', 'task-2'), ('task-1', 'task-3'), ('task-2', 'task-3')]
    pair_reviews = [PairReview(case_id=runs[0].case_id, run_id=runs[0].run_id, task_id_a=a, task_id_b=b, verdict=Verdict.DUPLICATE if index == 0 else Verdict.DISTINCT, reviewer='expert') for index, (a, b) in enumerate(pairs)]
    pair_reviews.append(PairReview(case_id=runs[1].case_id, run_id=runs[1].run_id, task_id_a='task-1', task_id_b='task-2', verdict=Verdict.DUPLICATE, reviewer='expert'))
    (reviews / 'task_reviews.jsonl').write_text(''.join(review.model_dump_json() + '\n' for review in task_reviews))
    (reviews / 'pair_reviews.jsonl').write_text(''.join(review.model_dump_json() + '\n' for review in pair_reviews))
    report = build_report(path)
    assert report['summary']['confirmed_task_validity']['measured_count'] == 1
    assert report['summary']['confirmed_task_validity']['mean'] == pytest.approx(0.8)
    assert report['summary']['confirmed_redundancy_rate']['measured_count'] == 1
    assert report['summary']['confirmed_redundancy_rate']['mean'] == pytest.approx(1 / 3)
    partial = report['runs'][1]
    assert partial['task_validity']['score'] is None
    assert partial['task_validity']['partial_score'] == 1
    assert partial['redundancy']['rate'] is None
    assert partial['redundancy']['partial_rate'] == 1


def test_unassessed_pair_does_not_complete_review():
    plan = sample_plan()
    reviews = [PairReview(case_id='c', run_id='r', task_id_a=a, task_id_b=b, verdict=Verdict.NOT_ASSESSED, reviewer='expert') for a, b in [('task-1', 'task-2'), ('task-1', 'task-3'), ('task-2', 'task-3')]]
    result = redundancy_rate('c', 'r', plan, reviews)
    assert result['status'] != 'confirmed'
    assert result['rate'] is None
    assert result['reviewed_pair_count'] == 0


def test_raw_format_is_checked_before_normalization():
    assert validate_raw_output({'message': {'content': json.dumps(sample_plan())}})['valid'] is True
    assert validate_raw_output({'message': {'content': json.dumps({'research_plan': sample_plan()})}})['valid'] is False
    assert validate_raw_output({'message': {'content': ''}})['valid'] is False
    assert validate_raw_output(None)['valid'] is None


class RecordedClient(LLMClient):
    def __init__(self, failure=None):
        self.last_call = None
        self.failure = failure

    async def generate_plan(self, query, system_prompt):
        plan = sample_plan()
        plan['original_query'] = query
        self.last_call = LLMCallRecord(provider='ollama', host='http://localhost:11434', timeout_seconds=600, request={'model': 'actual-model', 'messages': [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': query}], 'options': {'temperature': 0.7, 'num_ctx': 4096}, 'think': False, 'stream': False})
        if self.failure == 'timeout':
            self.last_call.error_type = 'model_timeout'
            raise LLMError('timed out', error_type='model_timeout')
        self.last_call.response = {'model': 'actual-model', 'message': {'content': 'bad JSON' if self.failure else json.dumps(plan)}, 'total_duration': 1_200_000_000, 'load_duration': 200_000_000, 'prompt_eval_duration': 100_000_000, 'eval_duration': 900_000_000, 'prompt_eval_count': 11, 'eval_count': 22}
        if self.failure:
            self.last_call.error_type = 'output_format_error'
            raise LLMError('invalid research plan', error_type='output_format_error')
        return plan


@pytest.mark.asyncio
async def test_runner_records_actual_trace_balanced_schedule_and_preserves_existing_bytes(tmp_path, monkeypatch):
    case_ids = ['simple-01', 'simple-02', 'medium-01', 'medium-04', 'complex-01']
    path = tmp_path / 'runs.jsonl'
    legacy = PlannerRun(case_id='old', repeat_index=1, success=False, error_type='model_timeout', model_provider='old', model_id='old', prompt_sha256='old', prompt_path='old')
    original = legacy.model_dump_json() + '\n'
    path.write_text(original)
    clients = []

    def factory(settings):
        client = RecordedClient()
        clients.append(client)
        return client

    monkeypatch.setattr('evaluation.runner.create_llm_client', factory)
    records = await execute_baseline(path, repeats=3, case_ids=case_ids)
    assert len(records) == 15
    assert Counter(record.case_id for record in records) == {case: 3 for case in case_ids}
    assert [record.case_id for record in records] == case_ids * 3
    assert path.read_text().startswith(original)
    for record, client in zip(records, clients, strict=True):
        assert record.request_parameters == client.last_call.request
        assert record.temperature == 0.7  # deliberately differs from production's 0
        assert record.model_id == 'actual-model'
        assert record.timeout_seconds == 600
        assert record.input_tokens == 11 and record.output_tokens == 22
        assert record.load_duration_ms == 200
        assert record.generation_duration_ms == 900
        assert record.raw_response == client.last_call.response
    report = build_report(path)
    assert report['summary']['format_compliance']['rate_all_attempts'] is None  # legacy raw data unknown
    before = path.read_bytes()
    output = tmp_path / 'report'
    write_reports(report, output)
    with pytest.raises(FileExistsError):
        write_reports(report, output)
    assert path.read_bytes() == before


@pytest.mark.asyncio
async def test_failed_runs_preserve_received_usage_and_use_all_attempts_denominator(tmp_path, monkeypatch):
    clients = iter([RecordedClient(), RecordedClient('invalid'), RecordedClient('timeout')])
    monkeypatch.setattr('evaluation.runner.create_llm_client', lambda settings: next(clients))
    path = tmp_path / 'runs.jsonl'
    records = await execute_baseline(path, repeats=3, case_ids=['simple-01'])
    assert records[1].raw_response['message']['content'] == 'bad JSON'
    assert records[1].output_tokens == 22
    assert records[2].input_tokens is None and records[2].load_duration_ms is None
    report = build_report(path)
    assert report['summary']['success_rate'] == pytest.approx(1 / 3)
    compliance = report['summary']['format_compliance']
    assert compliance['valid_count'] == 1
    assert compliance['invalid_count'] == 1
    assert compliance['not_evaluable_count'] == 1
    assert compliance['rate_all_attempts'] == pytest.approx(1 / 3)
    assert compliance['rate_among_evaluable_responses'] == pytest.approx(1 / 2)
    assert report['summary']['failure_categories'] == {'output_format_error': 1, 'model_timeout': 1}


@pytest.mark.asyncio
@pytest.mark.parametrize('kwargs', [{'repeats': 0}, {'case_ids': ['unknown']}, {'case_ids': ['simple-01', 'simple-01']}, {'case_ids': ['simple-01'], 'limit': 1}])
async def test_invalid_selection_does_not_create_output(tmp_path, kwargs):
    path = tmp_path / 'runs.jsonl'
    with pytest.raises(ValueError):
        await execute_baseline(path, **kwargs)
    assert not path.exists()


@pytest.mark.parametrize('relevant_count, expected_status', [(3, 'not_evaluable'), (7, 'provisional_pass')])
def test_search_gate_checks_corpus_capacity_without_rescaling_precision(tmp_path, monkeypatch, relevant_count, expected_status):
    from evaluation import battery_search

    identifiers = [f'P{index}' for index in range(relevant_count)]
    gold = {'gold_status': 'provisional', 'axes': [{
        'axis_id': 'test-axis', 'key_paper_ids': identifiers,
        'relevant_paper_ids': identifiers,
    }]}
    (tmp_path / 'search_gold.json').write_text(json.dumps(gold))
    monkeypatch.setattr(battery_search, 'DATA', tmp_path)
    ranks = tmp_path / 'ranks.jsonl'
    ranks.write_text(json.dumps({'task_id': 'test-axis', 'search': {
        'papers': [{'source_id': identifier, 'relevance': [{'label': 'direct'}]}
                   for identifier in identifiers],
        'relevance_calls': [], 'relevance_errors': [],
    }}) + '\n')
    output = tmp_path / 'score.json'
    battery_search.score(ranks, output)
    score = json.loads(output.read_text())
    assert score['macro_recall_at_10'] == 1
    assert score['macro_precision_at_10'] == relevant_count / 10
    assert score['max_possible_macro_precision_at_10'] == relevant_count / 10
    assert score['first_gate']['status'] == expected_status


@pytest.mark.parametrize('reviews, expected', [
    ([{'task_id': 'other', 'label': 'excluded'}, {'task_id': 'target', 'label': 'direct'}], 'direct'),
    ([{'task_id': 'other', 'label': 'direct'}], 'unassessed'),
    ([], 'unassessed'),
    ([{'label': 'background'}], 'background'),
])
def test_search_score_uses_current_task_review(reviews, expected):
    from evaluation.battery_search import task_label
    assert task_label({'relevance': reviews}, 'target') == expected


@pytest.mark.parametrize("source_id", ["P1", "provider-local-id"])
def test_search_audit_preserves_first_duplicate_and_separates_api_success(tmp_path, monkeypatch, source_id):
    from evaluation import battery_search
    monkeypatch.setattr(battery_search, 'DATA', tmp_path)
    (tmp_path / 'inputs').mkdir()
    (tmp_path / 'inputs/search_corpus.jsonl').write_text(json.dumps({
        'paper_id': 'P1', 'identifier': '10.1234/test',
    }) + '\n')
    (tmp_path / 'search_gold.json').write_text(json.dumps({
        'gold_status': 'provisional', 'axes': [{
            'axis_id': 'target', 'key_paper_ids': ['P1'], 'relevant_paper_ids': ['P1'],
        }],
    }))
    paper = {'source_id': source_id, 'doi': 'https://doi.org/10.1234/TEST', 'abstract': 'Evidence.',
             'relevance': [{'task_id': 'other', 'label': 'excluded'}, {'task_id': 'target', 'label': 'direct'}]}
    ranks = tmp_path / 'ranks.jsonl'
    ranks.write_text(json.dumps({'task_id': 'target', 'search': {
        'papers': [paper, {**paper, 'relevance': [{'task_id': 'target', 'label': 'excluded'}]}],
        'relevance_calls': [], 'relevance_errors': [],
        'attempts': [
            {'source': 'local', 'query': 'a', 'result_count': 0, 'elapsed_ms': 1},
            {'source': 'local', 'query': 'b', 'error': 'HTTP 429', 'elapsed_ms': 1},
            {'source': 'local', 'query': 'c', 'skipped': True, 'elapsed_ms': 0},
        ],
    }}) + '\n')
    output = tmp_path / 'score.json'
    battery_search.score(ranks, output)
    result = json.loads(output.read_text())
    assert result['macro_recall_at_10'] == 1
    assert result['macro_precision_at_10'] == .1
    assert result['diagnostics']['duplicate_record_count'] == 1
    assert result['diagnostics']['identity_mismatch_count'] == 0
    assert result['diagnostics']['direct_precision'] == 1
    availability = result['diagnostics']['availability'][0]
    assert availability['requests'] == 2
    assert availability['empty_responses'] == 1
    assert availability['skipped'] == 1
    assert availability['success_rate'] == .5
