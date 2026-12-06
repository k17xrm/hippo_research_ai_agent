"""Optional IEEE Xplore metadata adapter; requires an existing API key."""

import json
import os
from urllib.parse import urlencode

from schemas.paper import Paper, PaperSource
from tools.base import HTTPPaperSearchProvider
from tools.metadata import iso_date, plain_text, public_url
from tools.search_constraints import SearchFilters


class IEEESearch(HTTPPaperSearchProvider):
    name = "ieee"
    endpoint = "https://ieeexploreapi.ieee.org/api/v1/search/articles"
    min_interval = 1.0

    def __init__(self, api_key: str | None = None, *, retries: int = 1) -> None:
        super().__init__(retries=retries)
        self._api_key = api_key or os.getenv("IEEE_XPLORE_API_KEY")
        if not self._api_key:
            raise ValueError("IEEE Xplore requires IEEE_XPLORE_API_KEY.")

    async def search(self, query: str, limit: int) -> list[Paper]:
        return await self.search_filtered(query, limit, SearchFilters())

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        if not query.strip() or not 1 <= limit <= 100:
            raise ValueError("Use a nonempty query and a limit between 1 and 100.")
        parameters = {"apikey": self._api_key, "format": "json", "querytext": query, "max_records": limit, "start_record": 1}
        if filters.start_date:
            parameters["start_year"] = filters.start_date.year
        if filters.end_date:
            parameters["end_year"] = filters.end_date.year
        payload = json.loads(await self.request_text(f"{self.endpoint}?{urlencode(parameters)}"))
        items = payload.get("articles")
        if items is None and str(payload.get("total_records")) == "0":
            items = []
        if not isinstance(items, list):
            raise ValueError("IEEE Xplore returned no article list.")
        papers = []
        for item in items:
            if not item.get("article_number") or not item.get("title"):
                continue
            papers.append(Paper(
                source=PaperSource.IEEE, source_id=str(item["article_number"]), title=plain_text(item["title"]),
                abstract=plain_text(item.get("abstract")),
                authors=[author["full_name"] for author in (item.get("authors") or {}).get("authors", []) if author.get("full_name")],
                year=item.get("publication_year"), published_date=iso_date(item.get("publication_date")),
                venue=item.get("publication_title"), doi=item.get("doi"),
                url=public_url(item.get("html_url")) or public_url(item.get("abstract_url")) or f'https://ieeexplore.ieee.org/document/{item["article_number"]}',
                citation_count=item.get("citing_paper_count"), search_query=query,
            ))
        return papers
