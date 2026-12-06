"""Recover missing abstracts by exact identity; cache evidence without changing retrieval."""

import asyncio
import hashlib
import ipaddress
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import socket
import time
from typing import Protocol
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from schemas.abstract import AbstractAttempt, AbstractRecord
from schemas.paper import Paper
from tools.abstract_parsing import clean_abstract, identity_matches, normalize_doi, normalize_title, parse_article_html, parse_pdf_abstract
from tools.base import HTTPPaperSearchProvider
from tools.metadata import public_url
from tools.openalex import abstract_text


class AbstractEnricher(Protocol):
    async def enrich(self, papers: list[Paper]) -> list[Paper]: ...


@dataclass
class FetchedEvidence:
    url: str
    content_type: str
    data: bytes


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.port not in {None, 80, 443}:
        raise ValueError("Only public HTTP(S) paper URLs are supported.")
    addresses = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(address[4][0]).is_global for address in addresses):
        raise ValueError("Paper URL does not resolve exclusively to public addresses.")


def read_public_evidence(url: str, headers: dict[str, str]) -> FetchedEvidence:
    opener = build_opener(NoRedirect())
    original_host = urlsplit(url).hostname
    for _ in range(5):
        validate_public_url(url)
        request_headers = {"User-Agent": "research-hippo/0.1", **headers}
        if urlsplit(url).hostname != original_host:
            request_headers = {key: value for key, value in request_headers.items() if key.casefold() not in {"x-api-key", "authorization"}}
        try:
            with opener.open(Request(url, headers=request_headers), timeout=8) as response:
                content_type = response.headers.get_content_type()
                limit = 8_000_000 if content_type == "application/pdf" else 2_000_000
                data = response.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("Paper response exceeds the bounded download size.")
                return FetchedEvidence(url, content_type, data)
        except HTTPError as exc:
            if exc.code in {301, 302, 303, 307, 308} and exc.headers.get("Location"):
                url = urljoin(url, exc.headers["Location"])
                continue
            raise
    raise ValueError("Too many paper URL redirects.")


class PaperAbstractEnricher:
    def __init__(self, cache_dir: Path | None = None, *, budget_seconds: float = 40) -> None:
        self.cache_dir = cache_dir if cache_dir is not None else Path(__file__).resolve().parents[1] / "storage" / "abstract_cache"
        self.budget_seconds = budget_seconds
        self._memory: dict[str, tuple[AbstractRecord | None, list[AbstractAttempt]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._next: dict[str, float] = {}
        self._blocked: dict[str, float] = {}
        self._slots = asyncio.Semaphore(3)

    async def enrich(self, papers: list[Paper]) -> list[Paper]:
        return list(await asyncio.gather(*(self._enrich_one(paper) for paper in papers)))

    def _key(self, paper: Paper) -> str:
        identity = normalize_doi(paper.doi) or paper.arxiv_id or normalize_title(paper.title)
        return hashlib.sha256(identity.encode()).hexdigest()

    def _cached(self, key: str, paper: Paper) -> AbstractRecord | None:
        for path in sorted(self.cache_dir.glob(f"{key}-*.json"), reverse=True):
            try:
                record = AbstractRecord.model_validate_json(path.read_text())
                if record.fetched_at < datetime.now(timezone.utc) - timedelta(days=30):
                    continue
                if record.sha256 != hashlib.sha256(record.text.encode()).hexdigest():
                    continue
                if identity_matches(paper.title, paper.doi, [record.title], [record.doi] if record.doi else []):
                    return record
            except (ValueError, OSError):
                continue
        return None

    def _save(self, key: str, record: AbstractRecord) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        name = f'{key}-{record.fetched_at.strftime("%Y%m%d%H%M%S%f")}-{record.sha256[:12]}.json'
        with (self.cache_dir / name).open("x", encoding="utf-8") as handle:
            handle.write(record.model_dump_json(indent=2))

    async def _enrich_one(self, paper: Paper) -> Paper:
        if paper.abstract and paper.abstract.strip():
            return paper
        key = self._key(paper)
        async with self._locks.setdefault(key, asyncio.Lock()):
            cached = key in self._memory
            if not cached:
                disk = self._cached(key, paper)
                if disk:
                    self._memory[key] = disk, [AbstractAttempt(source="cache", url=disk.url, status="cache_hit", detail="disk")]
                else:
                    attempts = []
                    record = None
                    async with self._slots:
                        try:
                            async with asyncio.timeout(self.budget_seconds):
                                record = await self._recover(paper, attempts)
                        except TimeoutError:
                            attempts.append(AbstractAttempt(source="enrichment", url="", status="budget_exceeded", detail="Abstract recovery time budget reached."))
                        except Exception as exc:
                            attempts.append(AbstractAttempt(source="enrichment", url="", status="fetch_failed", detail=type(exc).__name__))
                    self._memory[key] = record, attempts
                    if record:
                        try:
                            self._save(key, record)
                        except OSError:
                            attempts.append(AbstractAttempt(source="cache", url=record.url, status="fetch_failed", detail="Cache write failed; recovered evidence retained in session."))
            record, attempts = self._memory[key]
            history = [*paper.abstract_attempts, *attempts]
            if cached:
                history.append(AbstractAttempt(source="cache", url=record.url if record else "", status="cache_hit", detail="session; previous failure also reused" if not record else "session"))
            updates = {"abstract_attempts": history}
            if record:
                updates.update(abstract=record.text, abstract_records=[*paper.abstract_records, record])
            return paper.model_copy(update=updates)

    async def _fetch(self, url: str, headers: dict[str, str] | None = None) -> FetchedEvidence:
        host = urlsplit(url).hostname or ""
        async with self._host_locks.setdefault(host, asyncio.Lock()):
            if self._blocked.get(host, 0) > time.monotonic():
                raise RuntimeError("Enrichment source cooling down after HTTP 429.")
            await asyncio.sleep(max(0, self._next.get(host, 0) - time.monotonic()))
            self._next[host] = time.monotonic() + 1
            try:
                return await asyncio.to_thread(read_public_evidence, url, headers or {})
            except HTTPError as exc:
                if exc.code == 429:
                    self._blocked[host] = time.monotonic() + max(60, HTTPPaperSearchProvider._retry_delay(exc, 60))
                raise

    async def _request(self, source: str, url: str, attempts: list[AbstractAttempt], headers=None) -> tuple[FetchedEvidence | None, AbstractAttempt]:
        started = time.perf_counter()
        attempt = AbstractAttempt(source=source, url=public_url(url) or "", status="not_provided")
        attempts.append(attempt)
        try:
            return await self._fetch(url, headers), attempt
        except asyncio.CancelledError:
            attempt.status, attempt.detail = "budget_exceeded", "Recovery cancelled at its time budget."
            raise
        except Exception as exc:
            attempt.status = "fetch_failed"
            attempt.detail = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            return None, attempt
        finally:
            attempt.elapsed_ms = (time.perf_counter() - started) * 1000

    def _record(self, paper: Paper, text: str, source: str, url: str, method: str) -> AbstractRecord:
        return AbstractRecord(source=source, url=public_url(url) or "", method=method, doi=paper.doi, title=paper.title, text=text, sha256=hashlib.sha256(text.encode()).hexdigest())

    async def _recover(self, paper: Paper, attempts: list[AbstractAttempt]) -> AbstractRecord | None:
        doi = normalize_doi(paper.doi)
        lookups = []
        if doi:
            # Exact DOI only: no new topic or private research question is sent.
            lookups.append(("europe_pmc", "https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urlencode({"query": f'DOI:"{doi}"', "format": "json", "resultType": "core", "pageSize": 1}), {}))
            if paper.source.value != "crossref":
                lookups.append(("crossref", "https://api.crossref.org/works/" + quote(doi, safe="/"), {}))
            params = {"api_key": os.environ["OPENALEX_API_KEY"]} if os.getenv("OPENALEX_API_KEY") else {}
            lookups.append(("openalex", "https://api.openalex.org/works/https://doi.org/" + quote(doi, safe="/") + ("?" + urlencode(params) if params else ""), {}))
            headers = {"x-api-key": os.environ["SEMANTIC_SCHOLAR_API_KEY"]} if os.getenv("SEMANTIC_SCHOLAR_API_KEY") else {}
            lookups.append(("semantic_scholar", "https://api.semanticscholar.org/graph/v1/paper/DOI:" + quote(doi, safe="/") + "?fields=title,abstract,externalIds", headers))
        for source, url, headers in lookups:
            fetched, attempt = await self._request(source, url, attempts, headers)
            if fetched is None:
                continue
            try:
                payload = json.loads(fetched.data)
                if source == "europe_pmc":
                    items = (payload.get("resultList") or {}).get("result") or []
                    item = items[0] if items else {}
                    titles, dois, text = [item.get("title", "")], [item.get("doi", "")], item.get("abstractText")
                elif source == "crossref":
                    item = payload.get("message") or {}
                    titles, dois, text = item.get("title") or [], [item.get("DOI", "")], item.get("abstract")
                elif source == "openalex":
                    titles, dois, text = [payload.get("title") or payload.get("display_name", "")], [payload.get("doi", "")], abstract_text(payload.get("abstract_inverted_index"))
                else:
                    titles, dois, text = [payload.get("title", "")], [(payload.get("externalIds") or {}).get("DOI", "")], payload.get("abstract")
                if not identity_matches(paper.title, doi, titles, dois):
                    attempt.status = "identity_mismatch" if any(titles) or any(dois) else "not_provided"
                    continue
                abstract = clean_abstract(text)
                if abstract:
                    attempt.status = "found"
                    return self._record(paper, abstract, source, fetched.url, "exact_doi")
            except (ValueError, TypeError, AttributeError):
                attempt.status, attempt.detail = "fetch_failed", "Invalid metadata response."
        pages = ([f"https://doi.org/{doi}"] if doi else []) + ([str(paper.url)] if paper.url else [])
        pdfs = []
        for url in list(dict.fromkeys(pages))[:2]:
            fetched, attempt = await self._request("publisher", url, attempts)
            if fetched is None:
                continue
            try:
                if fetched.data.startswith(b"%PDF") or fetched.content_type == "application/pdf":
                    parsed = await asyncio.to_thread(parse_pdf_abstract, fetched.data, paper.title, paper.doi)
                else:
                    parsed = parse_article_html(fetched.data.decode("utf-8", errors="replace"), fetched.url, paper.title, paper.doi)
                if not parsed.identity_verified:
                    attempt.status = "identity_mismatch"
                    continue
                if parsed.abstract:
                    attempt.status = "found"
                    return self._record(paper, parsed.abstract, "publisher", fetched.url, parsed.method)
                pdfs.extend(parsed.pdf_urls)
            except Exception as exc:
                attempt.status, attempt.detail = "fetch_failed", type(exc).__name__
        if paper.arxiv_id:
            pdfs.append(f"https://arxiv.org/pdf/{paper.arxiv_id}")
        for url in list(dict.fromkeys(pdfs))[:1]:
            fetched, attempt = await self._request("pdf", url, attempts)
            if fetched is None:
                continue
            try:
                if not fetched.data.startswith(b"%PDF"):
                    attempt.status = "unsupported"
                    continue
                parsed = await asyncio.to_thread(parse_pdf_abstract, fetched.data, paper.title, paper.doi)
                if not parsed.identity_verified:
                    attempt.status = "identity_mismatch"
                elif parsed.abstract:
                    attempt.status = "found"
                    return self._record(paper, parsed.abstract, "publisher", fetched.url, parsed.method)
            except Exception as exc:
                attempt.status, attempt.detail = "fetch_failed", type(exc).__name__
        return None
