"""Semantic Scholar relevance search; API key is optional and never included in results."""

import json
import os
from typing import Any
from urllib.parse import urlencode

from schemas.paper import Paper, PaperSource
from tools.base import HTTPPaperSearchProvider
from tools.search_constraints import SearchFilters


class SemanticScholarSearch(HTTPPaperSearchProvider):
    name = "semantic_scholar"
    endpoint = "https://api.semanticscholar.org/graph/v1/paper/search"
    min_interval = 1.0

    def __init__(self, api_key: str | None = None, *, retries: int = 1) -> None:
        super().__init__(retries=retries)
        self._api_key = api_key or os.getenv("SEMANTIC_SCHOLAR_API_KEY")
        self.min_interval = 1.0 if self._api_key else 3.0

    async def search(self, query: str, limit: int) -> list[Paper]:
        return await self.search_filtered(query, limit, SearchFilters())

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        if not query.strip() or not 1 <= limit <= 100:
            raise ValueError("Use a nonempty query and a limit between 1 and 100.")
        parameters = {
            "query": query, "limit": limit,
            "fields": "paperId,title,abstract,authors,year,publicationDate,venue,externalIds,url,citationCount",
        }
        if filters.start_date or filters.end_date:
            # Year filtering is deliberately coarse so records with an unknown
            # publication day remain available for conservative post-validation.
            parameters['year'] = f"{filters.start_date.year if filters.start_date else ''}-{filters.end_date.year if filters.end_date else ''}"
        params = urlencode(parameters)
        headers = {"x-api-key": self._api_key} if self._api_key else {}
        payload = json.loads(await self.request_text(f"{self.endpoint}?{params}", headers))
        if "data" not in payload:
            raise ValueError("Semantic Scholar returned no result data field.")
        return [self._to_paper(item, query) for item in payload["data"] if item.get("title")]

    @staticmethod
    def _to_paper(item: dict[str, Any], query: str) -> Paper:
        external_ids = item.get("externalIds") or {}
        return Paper(
            source=PaperSource.SEMANTIC_SCHOLAR, source_id=item["paperId"], title=item["title"],
            abstract=item.get("abstract"),
            authors=[author["name"] for author in item.get("authors") or [] if author.get("name")],
            year=item.get("year"), venue=item.get("venue") or None,
            published_date=item.get("publicationDate"),
            doi=external_ids.get("DOI"), arxiv_id=external_ids.get("ArXiv"),
            url=item.get("url") or None, citation_count=item.get("citationCount"), search_query=query,
        )
