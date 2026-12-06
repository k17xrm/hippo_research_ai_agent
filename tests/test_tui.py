import pytest
from textual.widgets import Input, Static

from ui.tui.app import ResearchHippoApp


@pytest.mark.asyncio
async def test_tui_mock_submission_completes() -> None:
    app = ResearchHippoApp(mock=True)
    async with app.run_test(size=(100, 40)) as pilot:
        topic = app.query_one("#topic", Input)
        topic.value = "Computer vision trends"
        topic.focus()
        await pilot.press("enter")
        await app.workers.wait_for_complete()
        await pilot.pause()

        result = str(app.query_one("#result-content", Static).render())
        assert "Concepts and scope" in result
        assert topic.disabled is False
        assert topic.value == "Computer vision trends"
        assert topic.cursor_position == len(topic.value)
        assert topic.has_focus


@pytest.mark.asyncio
async def test_tui_default_submission_analyzes_available_pdf_and_reports_missing_one(monkeypatch):
    from agents.analyst import AnalystAgent
    from agents.critic import CriticAgent
    from schemas.critic import CriticResult
    from agents.search import SearchAgent
    from schemas.analysis import PaperAnalysis
    from tools.full_text import FullText
    from llm.client import MockLLMClient
    from schemas.paper import Paper, PaperSource
    from schemas.search import SearchQueryPlan
    from tools.base import PaperSearchProvider

    class Queries:
        async def generate(self, plan):
            return SearchQueryPlan.model_validate({'tasks': [{'task_id': task.id, 'queries': ['marine pollution']} for task in plan.tasks]})
    class Source(PaperSearchProvider):
        name = 'fixture'
        async def search(self, query, limit):
            return [
                Paper(source=PaperSource.ARXIV, source_id='missing', title='Missing marine PDF', search_query=query),
                Paper(source=PaperSource.ARXIV, source_id='fixture', title='Marine pollution fixture', search_query=query),
            ]

    async def resolve(paper, path):
        if paper.source_id == 'missing':
            return FullText(None, 'HTTP 403')
        path.write_bytes(b'fixture')
        return FullText(path, 'verified', 'https://example.org/paper.pdf')

    async def analyze(self, path, *, paper_id, question, task_ids):
        assert path.read_bytes() == b'fixture'
        assert question == 'Marine pollution' and task_ids
        return PaperAnalysis(paper_id=paper_id, path=str(path), status='complete', sha256='fixture-sha', findings=[
            {'id':'f1', 'kind':'result', 'claim':'The trial measured runoff.',
             'status':'evidence_matched', 'evidence':[{'page':2, 'quote':'The trial measured runoff.'}]},
        ])

    async def critique(self, case, pdf_paths, *, expected_hashes, page_hints):
        assert pdf_paths['fixture'].read_bytes() == b'fixture'
        assert expected_hashes == {'fixture': 'fixture-sha'}
        assert page_hints == {'fixture': {2}}
        assert [claim.claim_id for claim in case.claims] == ['f1']
        return CriticResult(case_id=case.case_id, source_hashes=expected_hashes, verdicts=[
            {'claim_id':'f1', 'action':'reanalyze', 'error_type':'other', 'reason':'Check runoff conditions.'},
        ])

    monkeypatch.setattr(CriticAgent, 'run', critique)

    monkeypatch.setattr('core.orchestrator.resolve_full_text', resolve)
    monkeypatch.setattr(AnalystAgent, 'run', analyze)
    monkeypatch.setattr('ui.tui.app.create_llm_client', lambda *args, **kwargs: MockLLMClient())
    monkeypatch.setattr('core.orchestrator.SearchAgent', lambda **kwargs: SearchAgent([Source()], event_handler=kwargs['event_handler'], query_generator=Queries()))
    app = ResearchHippoApp()
    async with app.run_test(size=(100, 40)) as pilot:
        topic = app.query_one('#topic', Input)
        topic.value = 'Marine pollution'
        await pilot.press('enter')
        await app.workers.wait_for_complete()
        await pilot.pause()
        result = str(app.query_one('#result-content', Static).render())
        assert 'PAPER CANDIDATES: 2' in result
        assert 'Marine pollution fixture' in result
        assert 'PDF 미확보 · Missing marine PDF · HTTP 403' in result
        assert '완료 · fixture' in result
        assert 'f1 · 재분석 제안 · Check runoff conditions.' in result
        from textual.widgets import Label
        assert 'CRITIC AGENT' in str(app.query_one('#agent-name', Label).render())
        assert topic.has_focus and not topic.disabled
