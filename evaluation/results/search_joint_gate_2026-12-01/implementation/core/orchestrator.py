"""Own the default Planner → Search workflow and its shared session state."""

import asyncio
from pathlib import Path

from agents.analyst import AnalystAgent
from agents.planner import PlannerAgent
from agents.search import SearchAgent, SearchError, merge_search_results
from config.settings import Settings
from core.events import AgentStatus, EventHandler
from core.state import ResearchState
from llm.client import LLMClient
from llm.search import OllamaSearchQueryGenerator
from llm.search_relevance import OllamaRelevanceAssessor
from llm.search_ranking import OllamaEvidenceRanker
from tools.search_availability import summarize_availability
from tools.abstracts import PaperAbstractEnricher


class ResearchOrchestrator:
    def __init__(
        self, llm_client: LLMClient, event_handler: EventHandler | None = None, *,
        search_agent: SearchAgent | None = None, enable_search: bool = True,
        settings: Settings | None = None, paper_pdfs: dict[str, Path] | None = None,
    ) -> None:
        self.planner = PlannerAgent(llm_client, event_handler)
        if not enable_search and search_agent is not None:
            raise ValueError("An injected Search Agent requires enable_search=True.")
        self.search = None
        if enable_search:
            search_settings = settings or getattr(llm_client, "settings", None) or Settings.from_env()
            self.search = search_agent or SearchAgent(
                event_handler=event_handler,
                query_generator=OllamaSearchQueryGenerator(
                    search_settings
                ),
                relevance_assessor=OllamaRelevanceAssessor(search_settings),
                abstract_enricher=PaperAbstractEnricher(),
                candidate_limit=search_settings.search_candidate_limit,
                ranker=OllamaEvidenceRanker(search_settings),
            )
        if self.search is not None and self.search.event_handler is None:
            self.search.event_handler = event_handler
        self.state: ResearchState | None = None
        self.paper_pdfs = paper_pdfs or {}
        self.analyst = AnalystAgent(settings or getattr(llm_client, "settings", None) or Settings.from_env(),
                                    event_handler) if self.paper_pdfs else None

    async def run(self, user_query: str) -> ResearchState:
        self.state = ResearchState(user_query=user_query.strip())
        await self.planner.run(user_query, self.state)
        if self.search is not None:
            await self._search_plan()
        if self.analyst is not None:
            await self._analyze_papers(self.state, self.analyst)
        return self.state

    async def _analyze_papers(self, state: ResearchState, analyst: AnalystAgent) -> None:
        remaining = set(self.paper_pdfs)
        for paper in state.papers:
            identifiers = [key.casefold() for key in (paper.doi, paper.arxiv_id, paper.source_id) if key]
            attached = [key for key in identifiers if key in remaining]
            if not attached:
                continue
            if len({self.paper_pdfs[key] for key in attached}) > 1:
                state.warnings.append(f"논문 {paper.title}에 서로 다른 PDF가 연결됐습니다.")
                remaining.difference_update(attached)
                continue
            remaining.difference_update(attached)
            state.analysis_results.append(await analyst.run(
                self.paper_pdfs[attached[0]], paper_id=identifiers[0],
                question=state.user_query, task_ids=paper.matched_task_ids,
            ))
        state.warnings.extend(f"검색 결과에서 PDF를 연결할 ID를 찾지 못했습니다 · {key}" for key in sorted(remaining))

    async def _search_plan(self) -> None:
        assert self.state is not None and self.state.research_plan is not None and self.search is not None
        state, search = self.state, self.search
        state.search_performed = True
        state.current_status = AgentStatus.WORKING
        try:
            query_plan = await search.prepare(state.research_plan)
            state.search_query_plan = query_plan
        except SearchError as exc:
            state.current_status = AgentStatus.ERROR
            state.error_message = str(exc)
            raise
        finally:
            state.search_query_call = search.query_call
        queries = {entry.task_id: entry.queries for entry in query_plan.tasks}
        slots = asyncio.Semaphore(2)

        async def retrieve(task):
            async with slots:
                try:
                    return await search.run(task, queries=queries[task.id], research_query=state.user_query)
                except SearchError as exc:
                    if exc.result is None:
                        raise
                    return exc.result

        state.search_results = await asyncio.gather(*(retrieve(task) for task in state.research_plan.tasks))
        state.papers = merge_search_results(state.search_results)
        state.search_availability = summarize_availability(attempt for result in state.search_results for attempt in result.attempts)
        state.relevance_warnings = [message for result in state.search_results for message in [*result.relevance_errors, *result.ranking_errors]]
        state.warnings = [f"{result.task_id}: {source}: {message}" for result in state.search_results for source, message in result.source_failures.items()]
        all_failed = all(result.status == "failed" for result in state.search_results)
        state.current_status = AgentStatus.ERROR if all_failed else AgentStatus.COMPLETED
        if all_failed:
            state.error_message = "All task searches failed. See source/query errors."
        await search.emit(state.current_status, f"Search finished: {len(state.papers)} unique paper candidates; {len(state.warnings)} source warnings.")
