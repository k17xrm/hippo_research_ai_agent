"""Task-scoped scholarly retrieval with shared query generation and auditable results."""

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


class SearchError(RuntimeError):
    def __init__(self, message: str, result: SearchResult | None = None) -> None:
        super().__init__(message)
        self.result = result


def build_search_query(task: ResearchTask, research_query: str = "") -> str:
    """Fallback for explicit/direct callers; the live workflow uses English LLM queries."""
    return " ".join(f"{research_query} {task.title} {task.objective}".split())


def _normalized_title(title: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", title).casefold() if char.isalnum())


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
    items = list(papers)
    parents = list(range(len(items)))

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
        preferred = max(group, key=lambda paper: (paper.citation_count or 0, bool(paper.abstract)))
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
        for field in ("abstract_records", "abstract_attempts"):
            history = []
            for paper in group:
                for item in getattr(paper, field):
                    if item not in history:
                        history.append(item)
            updates[field] = history
        for field in ("abstract", "authors", "year", "published_date", "venue", "doi", "arxiv_id", "url"):
            if not getattr(preferred, field):
                updates[field] = next((getattr(paper, field) for paper in group if getattr(paper, field)), getattr(preferred, field))
        results.append(preferred.model_copy(update=updates))
    return rank_papers(results)


def rank_papers(papers: Iterable[Paper]) -> list[Paper]:
    priority = {RelevanceLabel.DIRECT: 3, RelevanceLabel.BACKGROUND: 2, RelevanceLabel.UNASSESSED: 1, RelevanceLabel.EXCLUDED: 0}
    return sorted(papers, key=lambda paper: (priority[paper.relevance_label], paper.year or 0, paper.citation_count or 0), reverse=True)


def merge_search_results(results: Iterable[SearchResult]) -> list[Paper]:
    """Deduplicate sources and preserve task-level selections in the combined view."""
    results = list(results)
    merged = deduplicate_papers(paper for result in results for paper in result.papers)
    if not any((result.ranking_method != 'legacy' or result.ranking_calls) and not result.ranking_errors for result in results):
        return merged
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
        if self.query_generator is None:
            raise SearchError("A search-query generator is required for the planned workflow.")
        try:
            self.research_query = plan.original_query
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
        if not 1 <= limit_per_source <= 100:
            raise SearchError("limit_per_source must be between 1 and 100")
        research_query = research_query or self.research_query
        filters = self.filters_by_task.get(task.id) or infer_date_filters(research_query, task.title, task.objective)
        queries = queries if queries is not None else [build_search_query(task, research_query)]
        queries = list(dict.fromkeys(" ".join(query.split()) for query in queries))
        if not 1 <= len(queries) <= 2 or any(not query for query in queries):
            raise SearchError("Provide one or two nonempty search queries.")
        await self.emit(AgentStatus.WORKING, f"[{task.id}] Searching {len(self.providers)} sources with {len(queries)} queries.")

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
                        if variant.strategy == "primary" and provider.name == "arxiv" and len(variants) > 1:
                            await self.emit(AgentStatus.WORKING, f"[{task.id}] arXiv returned zero papers; retrying once with topic and dates preserved.")
                    except Exception as exc:
                        attempts.append(SearchAttempt(**history, error=str(exc) or type(exc).__name__,
                                                      skipped=isinstance(exc, ProviderCooldownError), elapsed_ms=(time.perf_counter() - started) * 1000))
                        # Empty-result relaxation must never disguise a provider failure.
                        break
            return found, attempts

        responses = await asyncio.gather(*(collect(provider) for provider in self.providers))
        papers = [paper.model_copy(update={"matched_task_ids": list(dict.fromkeys([*paper.matched_task_ids, task.id]))}) for found, _ in responses for paper in found]
        attempts = [attempt for _, history in responses for attempt in history]
        failures = {f"{attempt.source}: {attempt.query}": attempt.error for attempt in attempts if attempt.error}
        failed = all(attempt.error is not None for attempt in attempts)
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
        else:
            reviewed = []
            for paper in result.papers:
                eligibility = date_eligibility(paper, filters)
                if eligibility == "out_of_scope":
                    reviewed.append(with_review(paper, PaperRelevance(task_id=task.id, label=RelevanceLabel.EXCLUDED, method="constraint", reason="요청한 날짜 범위 밖입니다.", evidence=f"published_date={paper.published_date}; year={paper.year}")))
                else:
                    reviewed.append(unassessed(paper, task.id, "관련성 검토기가 설정되지 않아 미검토 상태로 보존했습니다."))
            result.papers = rank_papers(reviewed)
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
