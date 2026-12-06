"""One public-query check per source; no Planner or model rerun."""

import asyncio
import hashlib
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

sys.path.insert(0, str(Path.cwd()))

from dotenv import load_dotenv
from tools.arxiv import ArxivSearch
from tools.crossref import CrossrefSearch
from tools.openalex import OpenAlexSearch
from tools.semantic_scholar import SemanticScholarSearch
from tools.search_constraints import SearchFilters


ROOT = Path(__file__).parent
QUERY = "battery thermal runaway prediction"
ANCHORS = ["battery", "thermal runaway"]


def redacted_url(url):
    parts = urlsplit(url)
    params = [(k, "REDACTED" if k.casefold() in {"apikey", "api_key"} else v) for k, v in parse_qsl(parts.query)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))


async def check(provider):
    reads = []
    original = provider._read_text
    def capture(url, headers):
        started = time.perf_counter()
        entry = {"url": redacted_url(url), "api_key_header_present": "x-api-key" in headers}
        try:
            body = original(url, headers)
            path = ROOT / f"{provider.name}_response_{len(reads)}.txt"
            for key in [getattr(provider, "_api_key", None)]:
                if key:
                    body = body.replace(key, "REDACTED")
            with path.open("x") as handle:
                handle.write(body)
            entry.update(response_file=path.name, response_sha256=hashlib.sha256(body.encode()).hexdigest())
            return body
        except Exception as exc:
            entry.update(error_type=type(exc).__name__)
            if isinstance(exc, HTTPError):
                entry["http_status"] = exc.code
            raise
        finally:
            entry["elapsed_ms"] = (time.perf_counter() - started) * 1000
            reads.append(entry)
    provider._read_text = capture
    variants = provider.query_variants(QUERY, ANCHORS, SearchFilters())
    attempts = []
    started = time.perf_counter()
    papers = []
    for variant in variants:
        attempt = {**asdict(variant), "original_query": QUERY}
        try:
            papers = await provider.search_planned(variant, 2, SearchFilters())
            attempt["result_count"] = len(papers)
            attempts.append(attempt)
            if papers:
                break
        except Exception as exc:
            attempt.update(error=str(exc), error_type=type(exc).__name__)
            attempts.append(attempt)
            break
    result = {"source": provider.name, "elapsed_ms": (time.perf_counter()-started)*1000,
              "attempts": attempts, "http_reads": reads,
              "papers": [paper.model_dump(mode="json") for paper in papers],
              "independent_relevance_review": False}
    with (ROOT / f"{provider.name}_smoke.json").open("x") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps({"source": provider.name, "papers": len(papers), "attempts": attempts, "elapsed_ms": result["elapsed_ms"]},ensure_ascii=False),flush=True)


async def main():
    load_dotenv()
    await asyncio.gather(*(check(provider) for provider in [ArxivSearch(retries=0), CrossrefSearch(retries=0), OpenAlexSearch(retries=0), SemanticScholarSearch(retries=0)]))


if __name__ == "__main__":
    asyncio.run(main())
