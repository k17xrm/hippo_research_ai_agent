"""OpenAlex works search and reconstruction of supplied abstract word positions."""

import json
import os
import re
from urllib.parse import urlencode

from schemas.paper import Paper, PaperSource
from tools.base import HTTPPaperSearchProvider
from tools.metadata import iso_date, public_url
from tools.search_constraints import SearchFilters


def abstract_text(index: dict | None) -> str | None:
    if not index:
        return None
    words = {position: word for word, positions in index.items() for position in positions if isinstance(position, int) and 0 <= position < 10000}
    return " ".join(words[position] for position in sorted(words)) or None


class OpenAlexSearch(HTTPPaperSearchProvider):
    name = "openalex"
    endpoint = "https://api.openalex.org/works"
    min_interval = 1.0

    def __init__(self, api_key: str | None = None, *, retries: int = 1) -> None:
        super().__init__(retries=retries)
        self._api_key = api_key or os.getenv("OPENALEX_API_KEY")

    async def search(self, query: str, limit: int) -> list[Paper]:
        return await self.search_filtered(query, limit, SearchFilters())

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        if not query.strip() or not 1 <= limit <= 100:
            raise ValueError("Use a nonempty query and a limit between 1 and 100.")
        parameters = {"search": query, "per_page": limit}
        conditions = []
        if filters.start_date:
            conditions.append(f"from_publication_date:{filters.start_date.isoformat()}")
        if filters.end_date:
            conditions.append(f"to_publication_date:{filters.end_date.isoformat()}")
        if conditions:
            parameters["filter"] = ",".join(conditions)
        if self._api_key:
            parameters["api_key"] = self._api_key
        payload = json.loads(await self.request_text(f"{self.endpoint}?{urlencode(parameters)}"))
        if not isinstance(payload.get("results"), list):
            raise ValueError("OpenAlex returned no result list.")
        papers = []
        for item in payload["results"]:
            if not item.get("id") or not (item.get("title") or item.get("display_name")):
                continue
            if item.get("type") not in {None, "article", "preprint", "review", "proceedings-article"}:
                continue
            location = item.get("primary_location") or {}
            source = location.get("source") or {}
            arxiv_id = None
            for origin in [location, *(item.get("locations") or [])]:
                match = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#]+)", origin.get("landing_page_url") or "")
                if match:
                    arxiv_id = re.sub(r"\.pdf$", "", match[1])
                    break
            oa_locations = [item.get("best_oa_location") or {}, location, *(item.get("locations") or [])]
            pdf_urls = list(dict.fromkeys(
                url for entry in oa_locations if entry.get("is_oa")
                if (url := public_url(entry.get("pdf_url")))
            ))
            papers.append(Paper(
                source=PaperSource.OPENALEX, source_id=item["id"].rsplit("/", 1)[-1],
                title=item.get("title") or item["display_name"], abstract=abstract_text(item.get("abstract_inverted_index")),
                authors=[entry["author"]["display_name"] for entry in item.get("authorships") or [] if (entry.get("author") or {}).get("display_name")],
                year=item.get("publication_year"), published_date=iso_date(item.get("publication_date")),
                venue=source.get("display_name"), doi=item.get("doi"), arxiv_id=arxiv_id,
                url=public_url(location.get("landing_page_url")) or public_url(item.get("doi")) or item["id"],
                pdf_urls=pdf_urls, citation_count=item.get("cited_by_count"), search_query=query,
            ))
        return papers
