from io import StringIO

import pytest
from rich.console import Console

from ui.cli import run_cli


@pytest.mark.asyncio
async def test_cli_mock_query() -> None:
    output = StringIO()
    console = Console(file=output, force_terminal=False, width=100)
    exit_code = await run_cli(mock=True, query="Robotics research", console=console)
    assert exit_code == 0
    assert "MODE: DEMO" in output.getvalue()
    assert "RESEARCH DECOMPOSITION" in output.getvalue()


from agents.search import SearchAgent
from llm.client import MockLLMClient
from schemas.paper import Paper, PaperSource
from schemas.search import SearchQueryPlan
from tools.base import PaperSearchProvider


class Queries:
    async def generate(self, plan):
        return SearchQueryPlan.model_validate({'tasks': [{'task_id': task.id, 'queries': ['ocean plastic pollution']} for task in plan.tasks]})


class Source(PaperSearchProvider):
    name = 'fixture'
    async def search(self, query, limit):
        return [Paper(source=PaperSource.ARXIV, source_id='fixture-id', title='Fixture [paper] title', url='https://arxiv.org/abs/2401.00001', search_query=query)]


@pytest.mark.asyncio
async def test_cli_default_flow_exports_search_history_without_model_or_network(monkeypatch, tmp_path):
    monkeypatch.setattr('ui.cli.create_llm_client', lambda *args, **kwargs: MockLLMClient())
    monkeypatch.setattr('core.orchestrator.SearchAgent', lambda **kwargs: SearchAgent([Source()], event_handler=kwargs['event_handler'], query_generator=Queries()))
    output = StringIO()
    path = tmp_path / 'session.json'
    code = await run_cli(query='Ocean plastic pollution', console=Console(file=output, width=120), output_path=path)
    assert code == 0
    assert 'PAPER CANDIDATES: 1' in output.getvalue()
    assert 'Fixture [paper] title' in output.getvalue()
    from core.state import ResearchState
    state = ResearchState.model_validate_json(path.read_text())
    assert len(state.search_results) == 4
    assert len(state.papers) == 1
    assert state.papers[0].url is not None
    assert all(result.attempts for result in state.search_results)
    original = path.read_bytes()
    assert await run_cli(query='topic', console=Console(file=StringIO()), output_path=path) == 2
    assert path.read_bytes() == original


@pytest.mark.asyncio
async def test_mock_flow_never_constructs_external_search(monkeypatch):
    def unexpected_search(**kwargs):
        raise AssertionError('Offline demo must not construct Search Agent')
    monkeypatch.setattr('core.orchestrator.SearchAgent', unexpected_search)
    assert await run_cli(mock=True, query='topic', console=Console(file=StringIO())) == 0


@pytest.mark.asyncio
async def test_failed_search_query_generation_preserves_failed_session(monkeypatch, tmp_path):
    from llm.client import LLMError, LLMCallRecord
    from core.state import ResearchState
    class BrokenQueries:
        last_call = None
        async def generate(self, plan):
            self.last_call = LLMCallRecord('ollama', 'http://localhost:11434', 600, {'model': 'qwen3:8b'}, {'message': {'content': 'invalid JSON'}}, 'output_format_error')
            raise LLMError('invalid query plan')
    monkeypatch.setattr('ui.cli.create_llm_client', lambda *args, **kwargs: MockLLMClient())
    monkeypatch.setattr('core.orchestrator.SearchAgent', lambda **kwargs: SearchAgent([Source()], event_handler=kwargs['event_handler'], query_generator=BrokenQueries()))
    path = tmp_path / 'failed-session.json'
    code = await run_cli(query='topic', console=Console(file=StringIO()), output_path=path)
    assert code == 1
    state = ResearchState.model_validate_json(path.read_text())
    assert state.current_status.value == 'error'
    assert state.research_plan is not None
    assert state.search_query_call['response']['message']['content'] == 'invalid JSON'
