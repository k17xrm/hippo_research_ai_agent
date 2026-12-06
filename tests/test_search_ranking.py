import json

import pytest
from ollama import ChatResponse

from agents.search import SearchAgent, merge_search_results
from config.settings import Settings
from llm.search_ranking import OllamaEvidenceRanker, RankingResult
from schemas.paper import Paper, SearchResult
from schemas.relevance import PaperRelevance
from schemas.research import ResearchTask
from tools.base import PaperSearchProvider


def candidates():
    return [Paper(source='arxiv', source_id=f'p{i}', title=f'Measured signal {i}',
                  abstract='Measured inputs support this experimental comparison.', search_query='signal')
            for i in range(12)]


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [None, 'unknown', 'duplicate', 'bad_evidence', 'timeout'])
async def test_ranker_preserves_candidates_and_falls_back_on_invalid_output(monkeypatch, failure):
    papers = candidates()
    before = {p.source_id: p.model_dump() for p in papers}
    async def chat(self, **request):
        if failure == 'timeout':
            raise TimeoutError('test')
        payload = json.loads(request['messages'][1]['content'])
        ids = [row['candidate_id'] for row in payload['candidates']][::-1]
        if failure == 'unknown': ids[0] = 'invented'
        if failure == 'duplicate': ids.append(ids[0])
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps({'judgments': [
            {'candidate_id': identifier, 'evidence_id': 'invented' if failure == 'bad_evidence' else 'a0',
             'utility': 3, 'study_role': 'comparison', 'reason': 'Measured comparison'} for identifier in ids
        ]})})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    result = await OllamaEvidenceRanker(Settings()).rank('signals', ResearchTask(id='t', title='signals', objective='Compare measured signals.'), papers)
    assert {p.source_id: p.model_dump() for p in result.papers} == before
    if failure:
        assert result.papers == papers
        assert result.errors
    else:
        assert result.papers != papers
        assert not result.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("in_place", [False, True])
async def test_search_rejects_ranker_that_changes_evidence(in_place):
    class Source(PaperSearchProvider):
        name = 'fixture'
        async def search(self, query, limit): return candidates()
    class BrokenRanker:
        async def rank(self, question, task, papers):
            if in_place:
                papers[0].title = 'invented'
                return RankingResult(papers)
            return RankingResult([papers[0].model_copy(update={'title': 'invented'})] + papers[1:])
    result = await SearchAgent([Source()], ranker=BrokenRanker()).run(
        ResearchTask(id='t', title='signals', objective='Compare measured signals.'), queries=['signal'])
    assert result.ranking_errors
    assert all(p.title != 'invented' for p in result.papers)


def test_combined_view_keeps_task_selection_ahead_of_newer_background():
    chosen, neighbor = candidates()[:2]
    chosen = chosen.model_copy(update={'year': 2020, 'relevance': [PaperRelevance(task_id='t', label='unassessed', reason='pending')]})
    neighbor = neighbor.model_copy(update={'year': 2026, 'relevance': [PaperRelevance(task_id='t', label='background', reason='context')]})
    result = SearchResult(task_id='t', query='signal', papers=[chosen, neighbor], ranking_calls=[{'stage': 'ranking'}])
    merged = merge_search_results([result])
    assert merged[0].source_id == chosen.source_id
    assert merged[0].relevance_label.value == 'unassessed'


@pytest.mark.asyncio
async def test_input_coverage_prioritizes_matching_sources_without_changing_labels(monkeypatch):
    async def unexpected_chat(*args, **kwargs):
        raise AssertionError('The typed input pool is already at most ten papers.')
    monkeypatch.setattr('ollama.AsyncClient.chat', unexpected_chat)
    papers = candidates()
    papers[-1] = papers[-1].model_copy(update={'abstract': 'Infrared vision localizes thermal precursors before cell failure.'})
    result = await OllamaEvidenceRanker(Settings()).rank(
        'battery warning', ResearchTask(id='thermal', title='열화상 전조 분석', objective='공간 전조를 조사한다.'), papers)
    assert result.papers[0].source_id == papers[-1].source_id
    assert result.papers[0].relevance_label.value == 'unassessed'
    assert len(result.papers) == len(papers)
    assert result.method == 'input_coverage'
    assert not result.calls


def test_diversity_selection_spreads_comparison_mechanisms():
    from llm.search_ranking import diverse_selection, ScoredCandidate
    items = [{'candidate_id': 'a', 'title': 'Gas sensor warning'},
             {'candidate_id': 'b', 'title': 'Gas sensor warning'},
             {'candidate_id': 'c', 'title': 'Electrochemical impedance diagnostics'}]
    judgments = {item['candidate_id']: ScoredCandidate(candidate_id=item['candidate_id'], evidence_id='a0',
                  utility=4, study_role='comparison', reason='comparison') for item in items}
    assert diverse_selection(items, judgments)[:2] == ['a', 'c']


@pytest.mark.parametrize('abstract, expected', [
    ('An infrared method predicts temperature from thermal images.', False),
    ('Simulation tests vary ambient temperatures for cell localization.', False),
    ('A stable interface avoids an external pressure package.', False),
    ('Internal and external resistance temperature detectors are evaluated.', True),
    ('Equivalent-circuit residual monitoring is evaluated with experimental datasets.', True),
    ('Temperature, pressure and force measurements characterize failure.', True),
])
def test_nonimaging_input_requires_measurement_evidence(abstract, expected):
    from llm.search_ranking import supports_inputs
    paper = candidates()[0].model_copy(update={'abstract': abstract})
    assert supports_inputs(paper, ['sensor']) is expected


@pytest.mark.parametrize('text, expected', [
    ('The study compares conventional monitoring signals.', True),
    ('Residual monitoring is evaluated with simulations and experimental datasets.', True),
    ('A counterfactual simulation engine estimates risk. Experimental results report prediction accuracy.', False),
    ('A method reports a warning time without any comparator.', False),
])
def test_reference_preference_requires_explicit_source_comparison(text, expected):
    from llm.search_ranking import comparison_anchor
    excerpt = comparison_anchor({'evidence': [{'id': 'a0', 'text': text}]})
    assert bool(excerpt) is expected
    if excerpt:
        assert excerpt in text
