"""Paper source contracts, request pacing, and bounded transient-error retries."""

import asyncio
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from schemas.paper import Paper
from tools.search_constraints import SearchFilters
from tools.query_strategy import ProviderQuery


class ProviderCooldownError(RuntimeError):
    """The provider was skipped; no request was dispatched for this call."""


class PaperSearchProvider(ABC):
    name: str

    @abstractmethod
    async def search(self, query: str, limit: int) -> list[Paper]:
        raise NotImplementedError

    async def search_filtered(self, query: str, limit: int, filters: SearchFilters) -> list[Paper]:
        """Legacy providers still work; Search reviews dates again after retrieval."""
        return await self.search(query, limit)

    def query_variants(self, query: str, subject_terms: list[str], filters: SearchFilters) -> list[ProviderQuery]:
        return [ProviderQuery(query)]

    async def search_planned(self, query: ProviderQuery, limit: int, filters: SearchFilters) -> list[Paper]:
        return await self.search_filtered(query.query, limit, filters)


class HTTPPaperSearchProvider(PaperSearchProvider):
    """Serialize requests per source instance, including retries and rate-limit waits."""

    min_interval: float = 1.0

    def __init__(self, *, retries: int = 1) -> None:
        self.retries = retries
        self._lock = asyncio.Lock()
        self._next_request = 0.0
        self._blocked_until = 0.0

    @staticmethod
    def _read_text(url: str, headers: dict[str, str]) -> str:
        with urlopen(Request(url, headers=headers), timeout=20) as response:
            return response.read().decode("utf-8")

    @staticmethod
    def _retry_delay(error: HTTPError, fallback: float) -> float:
        value = error.headers.get("Retry-After") if error.headers else None
        if value:
            try:
                return max(0.0, float(value))
            except ValueError:
                try:
                    return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError):
                    pass
        return fallback

    async def request_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        headers = {"User-Agent": "research-hippo/0.1", **(headers or {})}
        async with self._lock:
            remaining = self._blocked_until - time.monotonic()
            if remaining > 0:
                raise ProviderCooldownError(f"{self.name} cooldown after HTTP 429; skipped without a request ({remaining:.0f}s remaining)")
            for attempt in range(self.retries + 1):
                await asyncio.sleep(max(0.0, self._next_request - time.monotonic()))
                self._next_request = time.monotonic() + self.min_interval
                try:
                    return await asyncio.to_thread(self._read_text, url, headers)
                except HTTPError as exc:
                    delay = self._retry_delay(exc, 2.0 ** (attempt + 1))
                    if exc.code == 429 and (attempt == self.retries or delay > 30):
                        self._blocked_until = time.monotonic() + max(60.0, delay)
                    if exc.code not in {429, 500, 502, 503, 504} or attempt == self.retries:
                        raise RuntimeError(f"{self.name} HTTP {exc.code}") from exc
                    # Do not retry earlier than a long server-requested wait.
                    if delay > 30:
                        raise RuntimeError(f"{self.name} HTTP {exc.code}: retry after {delay:.0f}s") from exc
                    self._next_request = max(self._next_request, time.monotonic() + delay)
                except (URLError, TimeoutError, OSError) as exc:
                    if attempt == self.retries:
                        raise RuntimeError(f"{self.name} network request failed: {type(exc).__name__}") from exc
                    self._next_request = max(self._next_request, time.monotonic() + 2.0 ** (attempt + 1))
        raise RuntimeError(f"{self.name} request failed")
