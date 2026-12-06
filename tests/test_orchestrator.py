import pytest

from core.events import AgentStatus
from core.orchestrator import ResearchOrchestrator
from llm.client import MockLLMClient


@pytest.mark.asyncio
async def test_orchestrator_offline_mode_runs_only_planner() -> None:
    state = await ResearchOrchestrator(MockLLMClient(), enable_search=False).run("Battery recycling")
    assert state.current_status == AgentStatus.COMPLETED
    assert state.research_plan is not None
    assert state.research_plan.original_query == "Battery recycling"


import asyncio

from agents.search import SearchAgent
from schemas.paper import Paper, PaperSource
from schemas.search import SearchQueryPlan
from tools.base import PaperSearchProvider


class FixedQueries:
    async def generate(self, plan):
        return SearchQueryPlan.model_validate({'tasks': [{'task_id': task.id, 'queries': ['battery thermal imaging']} for task in plan.tasks]})


class SharedPaperProvider(PaperSearchProvider):
    name = 'test-source'
    def __init__(self, fail=False):
        self.fail = fail
        self.active = 0
        self.peak = 0
    async def search(self, query, limit):
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0)
        self.active -= 1
        if self.fail:
            raise RuntimeError('source unavailable')
        return [Paper(source=PaperSource.ARXIV, source_id='2401.00001', title='Example paper', search_query=query)]


@pytest.mark.asyncio
async def test_orchestrator_search_is_bounded_and_deduplicated_across_tasks():
    source = SharedPaperProvider()
    events = []
    agent = SearchAgent([source], query_generator=FixedQueries())
    state = await ResearchOrchestrator(MockLLMClient(), events.append, search_agent=agent).run('Battery thermal runaway')
    assert state.search_performed
    assert state.current_status is AgentStatus.COMPLETED
    assert len(state.search_results) == 4
    assert len(state.papers) == 1
    assert set(state.papers[0].matched_task_ids) == {f'task-{i}' for i in range(1, 5)}
    assert state.search_query_plan is not None
    assert source.peak == 2
    assert events[-1].agent == 'search'
    assert events[-1].status is AgentStatus.COMPLETED
    assert 'search_results' in state.model_dump_json()


@pytest.mark.asyncio
async def test_all_failed_searches_preserve_plan_and_history_in_error_state():
    state = await ResearchOrchestrator(MockLLMClient(), search_agent=SearchAgent([SharedPaperProvider(fail=True)], query_generator=FixedQueries())).run('topic')
    assert state.current_status is AgentStatus.ERROR
    assert state.research_plan is not None
    assert len(state.search_results) == 4
    assert all(result.status == 'failed' for result in state.search_results)
    assert state.warnings and state.error_message
    assert state.papers == []


@pytest.mark.asyncio
async def test_default_orchestrator_constructs_search_and_runs_it_after_planner(monkeypatch):
    order = []
    class OrderedPlanner(MockLLMClient):
        async def generate_plan(self, query, system_prompt):
            order.append('planner')
            return await super().generate_plan(query, system_prompt)
    class OrderedQueries(FixedQueries):
        async def generate(self, plan):
            assert plan.original_query == 'Research topic'
            assert len(plan.tasks) == 4
            order.append('search')
            return await super().generate(plan)
    source = SharedPaperProvider()
    monkeypatch.setattr('core.orchestrator.SearchAgent', lambda **kwargs: SearchAgent([source], query_generator=OrderedQueries(), event_handler=kwargs['event_handler']))
    state = await ResearchOrchestrator(OrderedPlanner()).run('Research topic')
    assert order == ['planner', 'search']
    assert state.search_performed and state.papers


@pytest.mark.asyncio
async def test_planner_failure_prevents_search_from_running():
    from agents.planner import PlannerError
    class InvalidPlanner(MockLLMClient):
        async def generate_plan(self, query, system_prompt):
            return {'original_query': query, 'research_goal': 'goal', 'tasks': []}
    class UnexpectedQueries:
        async def generate(self, plan):
            raise AssertionError('Search must wait for a valid Planner result')
    source = SharedPaperProvider()
    orchestrator = ResearchOrchestrator(InvalidPlanner(), search_agent=SearchAgent([source], query_generator=UnexpectedQueries()))
    with pytest.raises(PlannerError):
        await orchestrator.run('Research topic')
    assert not orchestrator.state.search_performed
    assert source.peak == 0


async def test_orchestrator_analyzes_one_attached_pdf_for_multiple_tasks(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock
    from schemas.analysis import PaperAnalysis

    path = tmp_path / "paper.pdf"
    analysis = PaperAnalysis(paper_id="2401.00001", path=str(path), status="partial")
    analyze = AsyncMock(return_value=analysis)
    monkeypatch.setattr("core.orchestrator.AnalystAgent.run", analyze)
    source = SharedPaperProvider()
    search = SearchAgent([source], query_generator=FixedQueries())

    state = await ResearchOrchestrator(
        MockLLMClient(), search_agent=search, paper_pdfs={"2401.00001": path},
    ).run("Battery thermal runaway")

    assert state.analysis_results == [analysis]
    analyze.assert_awaited_once_with(path, paper_id="2401.00001", question="Battery thermal runaway",
                                     task_ids=[f"task-{i}" for i in range(1, 5)])
