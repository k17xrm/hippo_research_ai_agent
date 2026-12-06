import pytest

from agents.search import SearchAgent, SearchError, build_search_query, deduplicate_papers
from schemas.paper import Paper, PaperSource
from schemas.research import ResearchTask
from tools.base import PaperSearchProvider


class FakeProvider(PaperSearchProvider):
    def __init__(self, name: str, papers: list[Paper] | None = None, error: Exception | None = None) -> None:
        self.name, self.papers, self.error = name, papers or [], error
        self.queries: list[tuple[str, int]] = []

    async def search(self, query: str, limit: int) -> list[Paper]:
        self.queries.append((query, limit))
        if self.error:
            raise self.error
        return self.papers


def paper(source: PaperSource, source_id: str, title: str, citations: int | None = None, doi: str | None = None) -> Paper:
    return Paper(source=source, source_id=source_id, title=title, citation_count=citations, doi=doi, search_query="query")


def task() -> ResearchTask:
    return ResearchTask(id="task-1", title="Thermal imaging", objective="Compare thermal features for early battery warning.")


def test_build_search_query_preserves_task_title_and_objective() -> None:
    assert build_search_query(task()) == "Thermal imaging Compare thermal features for early battery warning."


def test_deduplicate_prefers_higher_cited_doi_match() -> None:
    papers = deduplicate_papers([
        paper(PaperSource.ARXIV, "a", "Paper A", 3, "10.1/example"),
        paper(PaperSource.SEMANTIC_SCHOLAR, "s", "Different title", 12, "10.1/EXAMPLE"),
    ])
    assert len(papers) == 1
    assert papers[0].source is PaperSource.SEMANTIC_SCHOLAR


@pytest.mark.asyncio
async def test_search_agent_merges_results_and_retains_nonfatal_failure() -> None:
    first = FakeProvider("first", [paper(PaperSource.ARXIV, "1", "A paper", 2)])
    second = FakeProvider("second", error=RuntimeError("service unavailable"))
    result = await SearchAgent([first, second]).run(task(), limit_per_source=4)
    assert result.task_id == "task-1"
    assert len(result.papers) == 1
    assert result.source_failures == {f"second: {result.query}": "service unavailable"}
    assert result.status == "partial"
    assert len(result.attempts) == 2
    assert first.queries == [(result.query, 4)]


@pytest.mark.asyncio
async def test_search_agent_raises_only_when_all_sources_fail() -> None:
    agent = SearchAgent([FakeProvider("first", error=RuntimeError("down"))])
    with pytest.raises(SearchError, match="All paper-search"):
        await agent.run(task())


@pytest.mark.asyncio
async def test_search_agent_rejects_invalid_limit() -> None:
    with pytest.raises(SearchError, match="limit"):
        await SearchAgent([FakeProvider("first")]).run(task(), limit_per_source=0)


def test_dedup_matches_doi_less_title_and_retains_all_origins():
    first = paper(PaperSource.ARXIV, '2401.00001v1', 'A: Multimodal Study')
    first.abstract = 'Available abstract'
    second = paper(PaperSource.SEMANTIC_SCHOLAR, 'ss-1', 'A Multimodal Study', 7, 'https://doi.org/10.1/EXAMPLE')
    result = deduplicate_papers([first, second])
    assert len(result) == 1
    assert result[0].doi == '10.1/example'
    assert result[0].abstract == 'Available abstract'
    assert {origin.source for origin in result[0].provenance} == {PaperSource.ARXIV, PaperSource.SEMANTIC_SCHOLAR}
    assert len(first.provenance) == 1  # source records were not mutated


def test_dedup_uses_versionless_arxiv_ids_and_preserves_distinct_known_dois():
    first = paper(PaperSource.ARXIV, '2401.00001v1', 'Earlier title')
    second = paper(PaperSource.SEMANTIC_SCHOLAR, 'ss-1', 'Revised title')
    second.arxiv_id = '2401.00001v3'
    assert len(deduplicate_papers([first, second])) == 1
    ambiguous = [paper(PaperSource.SEMANTIC_SCHOLAR, 'a', 'Common title', doi='10.1/a'), paper(PaperSource.SEMANTIC_SCHOLAR, 'b', 'Common title'), paper(PaperSource.SEMANTIC_SCHOLAR, 'c', 'Common title', doi='10.1/c')]
    assert len(deduplicate_papers(ambiguous)) == 2


@pytest.mark.asyncio
async def test_empty_successful_source_plus_failed_source_is_partial_not_all_failed():
    result = await SearchAgent([FakeProvider('empty'), FakeProvider('down', error=RuntimeError('down'))]).run(task())
    assert result.status == 'partial'
    assert result.papers == []
    assert len(result.attempts) == 2


@pytest.mark.asyncio
async def test_complete_failure_keeps_all_attempts_on_exception():
    with pytest.raises(SearchError) as error:
        await SearchAgent([FakeProvider('down', error=RuntimeError('down'))]).run(task(), queries=['battery thermal imaging', 'battery infrared warning'])
    result = error.value.result
    assert result.status == 'failed'
    assert len(result.attempts) == 2
    assert all(attempt.error == 'down' for attempt in result.attempts)


def test_rejects_empty_or_duplicate_provider_names():
    with pytest.raises(ValueError):
        SearchAgent([])
    with pytest.raises(ValueError):
        SearchAgent([FakeProvider('same'), FakeProvider('same')])


def test_fallback_search_preserves_the_research_subject():
    assert build_search_query(task(), 'Battery thermal runaway').startswith('Battery thermal runaway')


async def test_search_agent_uses_configured_candidate_limit():
    provider = FakeProvider("first")
    await SearchAgent([provider], candidate_limit=12).run(task())
    assert [limit for _, limit in provider.queries] == [12]
