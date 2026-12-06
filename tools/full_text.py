"""Resolve public full text for a ranked paper and verify its identity."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

from schemas.paper import Paper
from tools.abstract_parsing import parse_article_html, parse_pdf_abstract
from tools.abstracts import read_public_evidence


@dataclass
class FullText:
    path: Path | None
    detail: str
    url: str | None = None


async def resolve_full_text(paper: Paper, path: Path) -> FullText:
    """Try explicit public PDF links, then one identity-checked publisher page."""
    urls = [str(url) for url in paper.pdf_urls]
    if paper.arxiv_id:
        urls.append(f"https://arxiv.org/pdf/{quote(paper.arxiv_id, safe='/')}")
    landing = f"https://doi.org/{quote(paper.doi, safe='/')}" if paper.doi else str(paper.url or "")
    if landing:
        urls.append(landing)
    attempts = []
    try:
        async with asyncio.timeout(20):
            for url in list(dict.fromkeys(urls))[:4]:
                try:
                    evidence = await asyncio.to_thread(read_public_evidence, url, {})
                    if not evidence.data.startswith(b"%PDF-") and url == landing:
                        article = parse_article_html(evidence.data.decode(errors="replace"), evidence.url, paper.title, paper.doi)
                        if article.identity_verified and article.pdf_urls:
                            evidence = await asyncio.to_thread(read_public_evidence, article.pdf_urls[0], {})
                    if not evidence.data.startswith(b"%PDF-"):
                        attempts.append("PDF 링크 없음")
                        continue
                    parsed = await asyncio.to_thread(parse_pdf_abstract, evidence.data, paper.title, paper.doi)
                    if not parsed.identity_verified:
                        attempts.append("PDF 제목 불일치 또는 읽기 실패")
                        continue
                    path.write_bytes(evidence.data)
                    return FullText(path, "공개 PDF 확인", evidence.url)
                except HTTPError as exc:
                    attempts.append(f"HTTP {exc.code}")
                except Exception as exc:
                    attempts.append(type(exc).__name__)
    except TimeoutError:
        attempts.append("PDF 확보 시간 초과")
    return FullText(None, ", ".join(dict.fromkeys(attempts)) or "공개 PDF 링크 없음")
