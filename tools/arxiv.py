"""arXiv Atom feed adapter with explicit keyword syntax and paced requests."""

import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import urlencode

from schemas.paper import Paper, PaperSource
from tools.base import HTTPPaperSearchProvider
from tools.search_constraints import SearchFilters
from tools.query_strategy import ProviderQuery, arxiv_queries

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"


class ArxivSearch(HTTPPaperSearchProvider):
    name = "arxiv"
    endpoint = "https://export.arxiv.org/api/query"
    min_interval = 3.0

    async def search(self, query: str, limit: int) -> list[Paper]:
        return await self.search_filtered(query, limit, SearchFilters())

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        return await self.search_planned(self.query_variants(query, [], filters)[0], limit, filters)

    def query_variants(self, query: str, subject_terms: list[str], filters: SearchFilters) -> list[ProviderQuery]:
        return arxiv_queries(query, subject_terms, filters)

    async def search_planned(self, query: ProviderQuery, limit: int, filters: SearchFilters) -> list[Paper]:
        if not query.api_query or not 1 <= limit <= 100:
            raise ValueError("Use a nonempty query and a limit between 1 and 100.")
        params = urlencode({"search_query": query.api_query, "start": 0, "max_results": limit, "sortBy": "relevance", "sortOrder": "descending"})
        root = ET.fromstring(await self.request_text(f"{self.endpoint}?{params}"))
        entries = root.findall(f"{ATOM}entry")
        if any("/api/errors" in (self._text(entry.find(f"{ATOM}id")) or "") for entry in entries):
            raise RuntimeError("arXiv returned an API query error.")
        return [self._to_paper(entry, query.query) for entry in entries]

    @staticmethod
    def _text(element: ET.Element | None) -> str | None:
        if element is None or element.text is None:
            return None
        return " ".join(element.text.split()) or None

    def _to_paper(self, entry: ET.Element, query: str) -> Paper:
        url = self._text(entry.find(f"{ATOM}id"))
        title = self._text(entry.find(f"{ATOM}title"))
        if not url or not title:
            raise ValueError("arXiv entry is missing its ID or title.")
        # Old-style IDs include an archive prefix, e.g. hep-th/9901001.
        arxiv_id = re.sub(r"^https?://(?:export\.)?arxiv\.org/abs/", "", url)
        published = self._text(entry.find(f"{ATOM}published"))
        return Paper(
            source=PaperSource.ARXIV, source_id=arxiv_id,
            title=title, abstract=self._text(entry.find(f"{ATOM}summary")),
            authors=[name for author in entry.findall(f"{ATOM}author") if (name := self._text(author.find(f"{ATOM}name")))],
            year=datetime.fromisoformat(published.replace("Z", "+00:00")).year if published else None,
            published_date=datetime.fromisoformat(published.replace("Z", "+00:00")).date() if published else None,
            doi=self._text(entry.find(f"{ARXIV}doi")), arxiv_id=arxiv_id,
            url=url, search_query=query,
        )
