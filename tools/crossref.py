"""Crossref publisher-deposited metadata search; no API key is required."""

import json
from urllib.parse import urlencode

from schemas.paper import Paper, PaperSource
from tools.base import HTTPPaperSearchProvider
from tools.metadata import crossref_date, plain_text, public_url
from tools.search_constraints import SearchFilters


class CrossrefSearch(HTTPPaperSearchProvider):
    name = "crossref"
    endpoint = "https://api.crossref.org/works"
    min_interval = 1.0

    async def search(self, query: str, limit: int) -> list[Paper]:
        return await self.search_filtered(query, limit, SearchFilters())

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        if not query.strip() or not 1 <= limit <= 100:
            raise ValueError("Use a nonempty query and a limit between 1 and 100.")
        parameters = {"query.bibliographic": query, "rows": limit, "sort": "relevance"}
        # Crossref ORs repeated type filters, ANDs these with date filters. Avoid
        # filling the requested result limit with books or supplementary files.
        conditions = ["type:journal-article", "type:proceedings-article", "type:posted-content"]
        if filters.start_date:
            conditions.append(f"from-pub-date:{filters.start_date.isoformat()}")
        if filters.end_date:
            conditions.append(f"until-pub-date:{filters.end_date.isoformat()}")
        if conditions:
            parameters["filter"] = ",".join(conditions)
        payload = json.loads(await self.request_text(f"{self.endpoint}?{urlencode(parameters)}"))
        items = (payload.get("message") or {}).get("items")
        if not isinstance(items, list):
            raise ValueError("Crossref returned no result items list.")
        papers = []
        for item in items:
            if not item.get("DOI") or not item.get("title"):
                continue
            if item.get("type") not in {None, "journal-article", "proceedings-article", "posted-content"}:
                continue
            title = plain_text(item["title"][0])
            if not title:
                continue
            year, published = crossref_date(item)
            papers.append(Paper(
                source=PaperSource.CROSSREF, source_id=item["DOI"].casefold(), title=title,
                abstract=plain_text(item.get("abstract")),
                authors=[" ".join(filter(None, [author.get("given"), author.get("family")])) or author.get("name", "") for author in item.get("author") or []],
                year=year, published_date=published, doi=item["DOI"],
                venue=next(iter(item.get("container-title") or []), None),
                url=public_url(item.get("URL")) or f'https://doi.org/{item["DOI"]}',
                citation_count=item.get("is-referenced-by-count"), search_query=query,
            ))
        return papers
