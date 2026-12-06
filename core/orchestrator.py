"""Coordinate the research workflow and its shared session state."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from agents.analyst import AnalystAgent
from agents.critic import CriticAgent
from agents.planner import PlannerAgent
from agents.search import SearchAgent, SearchError, merge_search_results
from config.settings import Settings
from core.events import AgentStatus, EventHandler
from core.state import AnalysisSourceStatus, ResearchState
from llm.client import LLMClient
from llm.search import OllamaSearchQueryGenerator
from llm.search_relevance import OllamaRelevanceAssessor
from llm.search_ranking import OllamaEvidenceRanker
from tools.search_availability import summarize_availability
from tools.abstracts import PaperAbstractEnricher
from schemas.relevance import RelevanceLabel
from schemas.analysis import PaperAnalysis
from schemas.critic import CriticCase, CriticClaim
from tools.full_text import resolve_full_text


class ResearchOrchestrator:
    def __init__(
        self, llm_client: LLMClient, event_handler: EventHandler | None = None, *,
        search_agent: SearchAgent | None = None, enable_search: bool = True,
        settings: Settings | None = None, paper_pdfs: dict[str, Path] | None = None,
        auto_analyze: bool = False,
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
        self.auto_analyze = auto_analyze
        analysis_settings = settings or getattr(llm_client, "settings", None)
        self.analyst = self.critic = None
        if self.paper_pdfs or auto_analyze:
            analysis_settings = analysis_settings or Settings.from_env()
            self.analyst = AnalystAgent(analysis_settings, event_handler)
            self.critic = CriticAgent(analysis_settings, event_handler)

    async def run(self, user_query: str) -> ResearchState:
        self.state = ResearchState(user_query=user_query.strip())
        await self.planner.run(user_query, self.state)
        if self.search is not None:
            await self._search_plan()
        if self.analyst is not None:
            await self._analyze_papers(self.state, self.analyst)
            if self.auto_analyze:
                await self._analyze_public_papers(self.state, self.analyst)
            if self.critic is not None and (self.state.critic_results or self.state.critic_warnings):
                count = sum(len(review.verdicts) for review in self.state.critic_results)
                failed = len(self.state.critic_warnings)
                await self.critic.emit(
                    AgentStatus.ERROR if failed and not count else AgentStatus.COMPLETED,
                    f"Critic 검토 종료 · 주장 {count}건 검토 · 실패 묶음 {failed}개",
                )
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
            path = self.paper_pdfs[attached[0]]
            result = await analyst.run(path, paper_id=identifiers[0], question=state.user_query,
                                       task_ids=paper.matched_task_ids)
            state.analysis_results.append(result)
            await self._review_analysis(state, result, path)
        state.warnings.extend(f"검색 결과에서 PDF를 연결할 ID를 찾지 못했습니다 · {key}" for key in sorted(remaining))

    async def _analyze_public_papers(self, state: ResearchState, analyst: AnalystAgent) -> None:
        ranked = [paper for paper in state.papers if paper.relevance_label in
                  {RelevanceLabel.DIRECT, RelevanceLabel.UNASSESSED}]
        ranked.sort(key=lambda paper: paper.relevance_label is RelevanceLabel.DIRECT, reverse=True)
        existing = {item.paper_id for item in state.analysis_results}
        targets = [(paper, (paper.doi or paper.arxiv_id or paper.source_id).casefold())
                   for paper in ranked]
        targets = [(paper, identity) for paper, identity in targets if identity not in existing][:8]
        if not targets:
            return
        await analyst.emit(AgentStatus.WORKING, "우선 후보의 공개 PDF를 찾는 중입니다.")
        analyzed = 0
        with TemporaryDirectory(prefix="hippo-full-text-") as folder:
            for index, (paper, identity) in enumerate(targets, 1):
                source = await resolve_full_text(paper, Path(folder) / f"{index}.pdf")
                state.analysis_sources.append(AnalysisSourceStatus(
                    paper_id=identity, title=paper.title,
                    status="downloaded" if source.path else "unavailable",
                    detail=source.detail, url=source.url,
                ))
                if not source.path:
                    continue
                result = await analyst.run(source.path, paper_id=identity, question=state.user_query,
                                           task_ids=paper.matched_task_ids)
                # The downloaded file is temporary. Keep its public URL and PDF hash in the session.
                if source.url:
                    result.source_url = source.url
                state.analysis_results.append(result)
                await self._review_analysis(state, result, source.path)
                analyzed += 1
                if analyzed >= 3:
                    break
        available = sum(row.status != "unavailable" for row in state.analysis_results)
        await analyst.emit(AgentStatus.COMPLETED, f"Analysis 종료 · 원문 분석 결과 {available}편")

    async def _review_analysis(self, state: ResearchState, result: PaperAnalysis, path: Path) -> None:
        if self.critic is None or not result.findings or not result.sha256:
            return
        # Review individual claims in bounded groups and keep failures separate.
        for start in range(0, len(result.findings), 6):
            group = result.findings[start:start + 6]
            claims = []
            for finding in group:
                text = finding.claim
                if finding.measurement:
                    details = finding.measurement.model_dump(exclude_none=True)
                    text += f" | Recorded measurement: {details}"
                claims.append(CriticClaim(claim_id=finding.id, text=text, evidence_paper_ids=[result.paper_id]))
            case = CriticCase(
                case_id=f"{result.paper_id}/review-{start // 6 + 1}",
                paper_ids=[result.paper_id], claims=claims,
                investigation_state="Initial full-text analysis. Recommend follow-up actions only.",
            )
            try:
                review = await self.critic.run(
                    case, {result.paper_id: path},
                    expected_hashes={result.paper_id: result.sha256},
                    page_hints={result.paper_id: {source.page for item in group for source in item.evidence}},
                )
                state.critic_results.append(review)
            except Exception as exc:
                warning = f"{case.case_id} · Critic 검토 실패 ({type(exc).__name__})"
                state.critic_warnings.append(warning)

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
