"""Task-scoped scholarly retrieval with shared query generation and auditable results."""
# 한국어: 과제 단위 학술 검색 에이전트. 공용 영어 쿼리 생성과 감사 가능한(호출 이력 보존) 결과를 제공한다.

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from collections.abc import Iterable
from dataclasses import asdict

from agents.base import BaseAgent
from core.events import AgentStatus, EventHandler
from llm.search import SearchQueryGenerator
from llm.search_relevance import RelevanceAssessor, unassessed, with_review
from llm.search_ranking import PaperRanker
from schemas.paper import Paper, SearchAttempt, SearchResult
from schemas.relevance import PaperRelevance, RelevanceLabel
from schemas.research import ResearchPlan, ResearchTask
from schemas.search import SearchQueryPlan
from tools.base import PaperSearchProvider, ProviderCooldownError
from tools.abstracts import AbstractEnricher
from schemas.abstract import AbstractAttempt
from tools.providers import default_providers
from tools.search_constraints import SearchFilters, date_eligibility, infer_date_filters
from tools.search_availability import summarize_availability


# 검색 실패 예외. 부분 결과(result)를 함께 실어 보낼 수 있다.
class SearchError(RuntimeError):
    def __init__(self, message: str, result: SearchResult | None = None) -> None:
        super().__init__(message)
        self.result = result


def build_search_query(task: ResearchTask, research_query: str = "") -> str:
    """Fallback for explicit/direct callers; the live workflow uses English LLM queries."""
    # 한국어: 직접 호출용 폴백 쿼리. 실운영 워크플로는 LLM이 만든 영어 쿼리를 사용한다.
    return " ".join(f"{research_query} {task.title} {task.objective}".split())


# 제목 비교용 정규화: 유니코드 NFKC + 소문자 + 영숫자만 남긴다.
def _normalized_title(title: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", title).casefold() if char.isalnum())


# 논문 신원 키: 출처+ID, DOI, 버전 접미사(vN)를 제거한 arXiv ID.
def _identities(paper: Paper) -> set[str]:
    keys = {f"source:{origin.source.value}:{origin.source_id}" for origin in paper.provenance}
    if paper.doi:
        keys.add(f"doi:{paper.doi}")
    arxiv_id = paper.arxiv_id or (paper.source_id if paper.source.value == "arxiv" else None)
    if arxiv_id:
        keys.add("arxiv:" + re.sub(r"v\d+$", "", arxiv_id.casefold()))
    return keys


def deduplicate_papers(papers: Iterable[Paper]) -> list[Paper]:
    """Merge strong IDs first, then titles without conflating conflicting known DOIs."""
    # 한국어: 강한 ID(DOI·arXiv)로 먼저 병합한 뒤 제목으로 병합하되, 알려진 DOI가 충돌하면 다른 논문으로 유지한다.
    items = list(papers)
    parents = list(range(len(items)))

    # union-find(경로 압축)로 중복 그룹을 찾는다.
    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    known: dict[str, int] = {}
    for index, paper in enumerate(items):
        for identity in _identities(paper):
            if identity in known:
                parents[root(index)] = root(known[identity])
            known[identity] = index
    # Resolve DOI conflicts at component level, including transitive title matches.
    # 한국어: DOI 충돌은 컴포넌트 단위로 해결하며, 전이적 제목 매칭도 포함한다.
    doi_sets: dict[int, set[str]] = {}
    for index, paper in enumerate(items):
        doi_sets.setdefault(root(index), set()).update([paper.doi] if paper.doi else [])
    titles: dict[str, list[int]] = {}
    for index, paper in enumerate(items):
        title = _normalized_title(paper.title)
        for previous in titles.get(title, []):
            first, second = root(index), root(previous)
            if first == second:
                break
            first_dois, second_dois = doi_sets.get(first, set()), doi_sets.get(second, set())
            if first_dois and second_dois and first_dois.isdisjoint(second_dois):
                continue
            parents[first] = second
            doi_sets[second] = first_dois | second_dois
            break
        titles.setdefault(title, []).append(index)
    groups: dict[int, list[Paper]] = {}
    for index, paper in enumerate(items):
        groups.setdefault(root(index), []).append(paper)
    results = []
    for group in groups.values():
        # 그룹 대표 논문: 인용 수 우선, 초록 보유 여부 차선.
        preferred = max(group, key=lambda paper: (paper.citation_count or 0, bool(paper.abstract)))
        # 출처·과제 매칭·관련성 검토 이력을 모두 보존해 병합한다.
        provenance = []
        for paper in group:
            for origin in paper.provenance:
                if origin not in provenance:
                    provenance.append(origin)
        updates = {
            "provenance": provenance,
            "matched_task_ids": list(dict.fromkeys(task_id for paper in group for task_id in paper.matched_task_ids)),
            "relevance": list({review.task_id: review for paper in group for review in paper.relevance}.values()),
        }
        for field in ("abstract_records", "abstract_attempts", "pdf_urls"):
            history = []
            for paper in group:
                for item in getattr(paper, field):
                    if item not in history:
                        history.append(item)
            updates[field] = history
        # 대표 논문의 빈 필드는 그룹 내 다른 논문 값으로 채운다.
        for field in ("abstract", "authors", "year", "published_date", "venue", "doi", "arxiv_id", "url"):
            if not getattr(preferred, field):
                updates[field] = next((getattr(paper, field) for paper in group if getattr(paper, field)), getattr(preferred, field))
        results.append(preferred.model_copy(update=updates))
    return rank_papers(results)


# 정렬 우선순위: 관련성 라벨(DIRECT>BACKGROUND>미검토>제외) → 연도 → 인용 수.
def rank_papers(papers: Iterable[Paper]) -> list[Paper]:
    priority = {RelevanceLabel.DIRECT: 3, RelevanceLabel.BACKGROUND: 2, RelevanceLabel.UNASSESSED: 1, RelevanceLabel.EXCLUDED: 0}
    return sorted(papers, key=lambda paper: (priority[paper.relevance_label], paper.year or 0, paper.citation_count or 0), reverse=True)


def merge_search_results(results: Iterable[SearchResult]) -> list[Paper]:
    """Deduplicate sources and preserve task-level selections in the combined view."""
    # 한국어: 출처 중복을 제거하고 과제별 선택을 보존한 통합 뷰를 만든다.
    results = list(results)
    merged = deduplicate_papers(paper for result in results for paper in result.papers)
    if not any((result.ranking_method != 'legacy' or result.ranking_calls) and not result.ranking_errors for result in results):
        return merged
    # RRF(역순위 융합) 점수 1/(60+순위)를 과제별·출처별로 합산해 통합 순위를 매긴다.
    task_scores = []
    for result in results:
        scores = {}
        for rank, paper in enumerate(result.papers[:10], 1):
            if paper.relevance_label is RelevanceLabel.EXCLUDED:
                continue
            for origin in paper.provenance:
                scores[(origin.source, origin.source_id)] = 1 / (60 + rank)
        task_scores.append(scores)

    def fused_score(paper: Paper) -> float:
        return sum(max((scores.get((origin.source, origin.source_id), 0)
                        for origin in paper.provenance), default=0) for scores in task_scores)

    return sorted(merged, key=fused_score, reverse=True)


class SearchAgent(BaseAgent):
    name = "search"

    def __init__(
        self,
        providers: list[PaperSearchProvider] | None = None,
        event_handler: EventHandler | None = None,
        *,
        query_generator: SearchQueryGenerator | None = None,
        relevance_assessor: RelevanceAssessor | None = None,
        abstract_enricher: AbstractEnricher | None = None,
        candidate_limit: int = 30,
        ranker: PaperRanker | None = None,
    ) -> None:
        super().__init__(event_handler)
        self.providers = providers if providers is not None else default_providers()
        # 제공자는 최소 1개, 이름은 고유해야 한다.
        if not self.providers or len({provider.name for provider in self.providers}) != len(self.providers):
            raise ValueError("Search requires at least one provider, with unique names.")
        self.query_generator = query_generator
        self.query_plan: SearchQueryPlan | None = None
        self.query_call: dict | None = None
        self.relevance_assessor = relevance_assessor
        self.abstract_enricher = abstract_enricher
        self.candidate_limit = candidate_limit
        self.ranker = ranker
        self.research_query = ""
        self.filters_by_task: dict[str, SearchFilters] = {}

    async def prepare(self, plan: ResearchPlan) -> SearchQueryPlan:
        await self.emit(AgentStatus.THINKING, "Generating English search queries from the research question and all tasks...")
        # 계획 전체에서 영어 검색 쿼리를 생성하고 Planner 과제와 일치하는지 검증한다.
        if self.query_generator is None:
            raise SearchError("A search-query generator is required for the planned workflow.")
        try:
            self.research_query = plan.original_query
            # 질문·과제 제목·목표에서 날짜 필터를 추론한다.
            self.filters_by_task = {task.id: infer_date_filters(plan.original_query, task.title, task.objective) for task in plan.tasks}
            self.query_plan = await self.query_generator.generate(plan)
            if {entry.task_id for entry in self.query_plan.tasks} != {task.id for task in plan.tasks}:
                raise ValueError("Search queries do not match the Planner tasks.")
            await self.emit(AgentStatus.WORKING, "Search queries validated; retrieving paper candidates.")
            return self.query_plan
        except Exception as exc:
            await self.emit(AgentStatus.ERROR, f"Search-query generation failed: {exc}")
            raise SearchError(f"Search-query generation failed: {exc}") from exc
        finally:
            # 쿼리 생성 호출 이력(재시도 횟수 포함)을 감사용으로 보존한다.
            call = getattr(self.query_generator, "last_call", None)
            self.query_call = asdict(call) if call is not None else None
            history = getattr(self.query_generator, "call_history", [])
            if self.query_call is not None and history:
                self.query_call['format_retry_count'] = len(history) - 1
                self.query_call['attempts'] = [asdict(item) for item in history]

    async def run(
        self, task: ResearchTask, limit_per_source: int | None = None, *,
        research_query: str = "", queries: list[str] | None = None,
    ) -> SearchResult:
        if limit_per_source is None:
            limit_per_source = self.candidate_limit
        # 소스당 후보 수는 1~100개로 제한한다.
        if not 1 <= limit_per_source <= 100:
            raise SearchError("limit_per_source must be between 1 and 100")
        research_query = research_query or self.research_query
        filters = self.filters_by_task.get(task.id) or infer_date_filters(research_query, task.title, task.objective)
        queries = queries if queries is not None else [build_search_query(task, research_query)]
        queries = list(dict.fromkeys(" ".join(query.split()) for query in queries))
        # 쿼리는 비어 있지 않은 1~2개만 허용한다.
        if not 1 <= len(queries) <= 2 or any(not query for query in queries):
            raise SearchError("Provide one or two nonempty search queries.")
        await self.emit(AgentStatus.WORKING, f"[{task.id}] Searching {len(self.providers)} sources with {len(queries)} queries.")

        # 제공자별 쿼리 변형을 순차 시도하고, 결과가 나오면 다음 변형은 건너뛴다.
        async def collect(provider: PaperSearchProvider) -> tuple[list[Paper], list[SearchAttempt]]:
            found, attempts = [], []
            subject_terms = self.query_plan.subject_terms if self.query_plan else []
            seen = set()
            for query in queries:
                variants = provider.query_variants(query, subject_terms, filters)
                for variant in variants:
                    identity = variant.api_query or variant.query
                    if identity in seen:
                        continue
                    seen.add(identity)
                    started = time.perf_counter()
                    history = dict(source=provider.name, query=variant.query, original_query=query,
                                   provider_query=variant.api_query or variant.query, strategy=variant.strategy)
                    try:
                        papers = await provider.search_planned(variant, limit_per_source, filters)
                        found.extend(papers)
                        attempts.append(SearchAttempt(**history, result_count=len(papers), elapsed_ms=(time.perf_counter() - started) * 1000))
                        if papers:
                            break
                        # arXiv primary가 0건이면 주제·날짜를 유지한 채 1회 재시도한다.
                        if variant.strategy == "primary" and provider.name == "arxiv" and len(variants) > 1:
                            await self.emit(AgentStatus.WORKING, f"[{task.id}] arXiv returned zero papers; retrying once with topic and dates preserved.")
                    except Exception as exc:
                        attempts.append(SearchAttempt(**history, error=str(exc) or type(exc).__name__,
                                                      skipped=isinstance(exc, ProviderCooldownError), elapsed_ms=(time.perf_counter() - started) * 1000))
                        # Empty-result relaxation must never disguise a provider failure.
                        # 한국어: 빈 결과 완화 재시도가 제공자 실패를 가려서는 안 된다. 실패 시 즉시 중단.
                        break
            return found, attempts

        # 모든 제공자를 병렬로 호출한다.
        responses = await asyncio.gather(*(collect(provider) for provider in self.providers))
        papers = [paper.model_copy(update={"matched_task_ids": list(dict.fromkeys([*paper.matched_task_ids, task.id]))}) for found, _ in responses for paper in found]
        attempts = [attempt for _, history in responses for attempt in history]
        failures = {f"{attempt.source}: {attempt.query}": attempt.error for attempt in attempts if attempt.error}
        failed = all(attempt.error is not None for attempt in attempts)
        # 상태 판정: 전체 실패=failed, 일부 실패=partial, 모두 성공=completed.
        result = SearchResult(
            task_id=task.id, query=queries[0], queries=queries,
            papers=deduplicate_papers(papers), source_failures=failures, attempts=attempts,
            status="failed" if failed else "partial" if failures else "completed",
            filters=filters, availability=summarize_availability(attempts),
        )
        if failed:
            await self.emit(AgentStatus.ERROR, f"[{task.id}] All paper-search sources failed.")
            raise SearchError(f"[{task.id}] All paper-search sources failed.", result)
        if failures:
            failed_requests = sum(attempt.error is not None and not attempt.skipped for attempt in attempts)
            skipped = sum(attempt.skipped for attempt in attempts)
            await self.emit(AgentStatus.WORKING, f"[{task.id}] {failed_requests} source/query requests failed; {skipped} skipped during cooldown; keeping successful results.")
        # 초록이 없는 후보는 논문 신원 기준으로 보강한다. 후보 집합이 바뀌면 거부한다.
        missing = sum(not paper.abstract or not paper.abstract.strip() for paper in result.papers)
        if missing and self.abstract_enricher is not None:
            await self.emit(AgentStatus.WORKING, f"[{task.id}] Recovering missing abstracts for {missing} candidates by paper identity.")
            try:
                enriched = await self.abstract_enricher.enrich(result.papers)
                expected = {(paper.source, paper.source_id) for paper in result.papers}
                if len(enriched) != len(result.papers) or {(paper.source, paper.source_id) for paper in enriched} != expected:
                    raise ValueError("Abstract enrichment changed the retrieved candidate set.")
                result.papers = enriched
            except Exception as exc:
                result.papers = [paper.model_copy(update={"abstract_attempts": [*paper.abstract_attempts, AbstractAttempt(source="enrichment", url="", status="fetch_failed", detail=type(exc).__name__)]}) if not paper.abstract else paper for paper in result.papers]
        await self.emit(AgentStatus.WORKING, f"[{task.id}] Reviewing {len(result.papers)} candidates against the research task.")
        # 관련성 검토는 후보 집합을 바꾸면 안 되며, 실패 시 원본 후보를 미검토 상태로 보존한다.
        if self.relevance_assessor is not None:
            try:
                assessment = await self.relevance_assessor.assess(research_query, task, result.papers, filters)
                expected = {(paper.source, paper.source_id) for paper in result.papers}
                received = {(paper.source, paper.source_id) for paper in assessment.papers}
                if received != expected or len(assessment.papers) != len(result.papers):
                    raise ValueError("Relevance review changed the retrieved candidate set.")
                result.papers = rank_papers(assessment.papers)
                result.relevance_calls = assessment.calls
                result.relevance_errors = assessment.errors
            except Exception as exc:
                result.papers = [unassessed(paper, task.id, "관련성 검토 실패: 원본 후보를 미검토 상태로 보존했습니다.") for paper in result.papers]
                result.relevance_errors = [f"{task.id}: relevance review failed: {type(exc).__name__}"]
        # 검토기가 없으면 날짜 범위 밖만 제외하고 나머지는 미검토로 보존한다.
        else:
            reviewed = []
            for paper in result.papers:
                eligibility = date_eligibility(paper, filters)
                if eligibility == "out_of_scope":
                    reviewed.append(with_review(paper, PaperRelevance(task_id=task.id, label=RelevanceLabel.EXCLUDED, method="constraint", reason="요청한 날짜 범위 밖입니다.", evidence=f"published_date={paper.published_date}; year={paper.year}")))
                else:
                    reviewed.append(unassessed(paper, task.id, "관련성 검토기가 설정되지 않아 미검토 상태로 보존했습니다."))
            result.papers = rank_papers(reviewed)
        # 랭킹은 후보 집합·논문 증거를 바꾸면 안 된다. 심층 복사본으로 원본을 보호한다.
        if self.ranker is not None:
            await self.emit(AgentStatus.WORKING, f"[{task.id}] Selecting complementary papers from source evidence...")
            try:
                expected = {(paper.source, paper.source_id): paper.model_dump() for paper in result.papers}
                ranked = await self.ranker.rank(
                    research_query, task, [paper.model_copy(deep=True) for paper in result.papers]
                )
                received = {(paper.source, paper.source_id): paper.model_dump() for paper in ranked.papers}
                if received != expected or len(ranked.papers) != len(result.papers):
                    raise ValueError("Ranking changed the candidate set or paper evidence.")
                result.papers = ranked.papers
                result.ranking_calls = ranked.calls
                result.ranking_errors = ranked.errors
                result.ranking_method = ranked.method
            except Exception as exc:
                result.ranking_errors.append(f"{task.id}: ranking failed: {type(exc).__name__}")
        await self.emit(AgentStatus.WORKING, f"[{task.id}] Found {len(result.papers)} candidates; relevance labels saved separately from API status.")
        return result
