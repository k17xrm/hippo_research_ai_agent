"""Read a paper, extract findings, and check their source text."""

import asyncio
from dataclasses import asdict
import json
from pathlib import Path
import re
import textwrap
import unicodedata

from agents.base import BaseAgent
from config.settings import Settings
from core.events import AgentStatus
from llm.client import LLMCallRecord
from llm.analysis_evidence import CitedAnalysis, source_bank, focused_sources
from schemas.analysis import FINDING_KINDS, Finding, FindingDraft, PaperAnalysis
from tools.paper_reader import PaperReadError, read_pdf


_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "analyst.md"
_PAGE_GROUP_LIMIT = 12_000
_NUMBER = re.compile(r"(?<![\d.])[+-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\d.])")
_REFERENCES = re.compile(r"(?:\d+\.?\s+)?(?:references|bibliography)", re.I)
_APPENDIX = re.compile(r"(?:appendix\b|supplementary materials?\b)", re.I)


def source_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def page_groups(pages: tuple[str, ...], *, limit: int = _PAGE_GROUP_LIMIT):
    group, size = [], 0
    in_references = False
    for number, page in enumerate(pages, 1):
        lines = []
        for line in page.splitlines():
            heading = line.strip()
            if _REFERENCES.fullmatch(heading) or _REFERENCES.fullmatch(re.sub(r"(?<=[A-Za-z]) (?=[A-Za-z])", "", heading)):
                in_references = True
            if in_references and _APPENDIX.match(heading):
                in_references = False
            if not in_references:
                lines.append(re.sub(r" {3,}", "  ", heading))
        compact = "\n".join(lines)
        for part in textwrap.wrap(compact, width=limit, replace_whitespace=False):
            if group and size + len(part) > limit:
                yield group
                group, size = [], 0
            group.append({"page": number, "text": part})
            size += len(part)
    if group:
        yield group


# Focused passes share whole-paper context instead of losing setup/result links
# across small page groups. No benchmark fields or paper-specific values are used.
FOCUS = {
    "method": "Describe the complete pipeline and how input channels/intermediate representations are combined.",
    "data": "Describe the experimental population, setup/trigger, raw counts, analysis subsets and exclusions together.",
    "evaluation": "Describe the full validation protocol and EACH test condition with its timing comparator/event, target horizon and split unit.",
    "result": "Extract the key own-study results with SAME-stage baseline means and condition-specific timing, event references and units.",
    "limitation": "Identify stated limits and the demonstrated experimental scope of key results; distinguish measured evidence from untested generalization.",
}


def table_excerpts(pages: tuple[str, ...], page_numbers: set[int]) -> list[dict]:
    excerpts = []
    remaining = 8000
    for index, page in enumerate(pages, 1):
        if index not in page_numbers:
            continue
        lines = [re.sub(r" {3,}", "  ", line.strip()) for line in page.splitlines()]
        selected = set()
        for line_index, line in enumerate(lines):
            if re.match(r"^(?:TABLE\s+[IVXLC]+\b|Table\s+\d+[.:])", line):
                selected.update(range(max(0, line_index - 1), min(len(lines), line_index + 30)))
        if selected and remaining:
            text = "\n".join(lines[i] for i in sorted(selected))[:remaining]
            excerpts.append({"page": index, "text": text})
            remaining -= len(text)
    return excerpts


def analysis_windows(document):
    primary = document.reading_order or document.pages
    for pages in page_groups(primary, limit=54_000):
        tables = table_excerpts(document.pages, {p["page"] for p in pages})
        yield pages, tables


def evidence_warnings(finding: FindingDraft, pages: list[dict]) -> list[str]:
    by_page: dict[int, list[str]] = {}
    for page in pages:
        by_page.setdefault(page["page"], []).append(source_text(page["text"]))
    warnings = []
    for item in finding.evidence:
        if not any(source_text(item.quote) in part for part in by_page.get(item.page, [])):
            warnings.append(f"PDF {item.page}쪽에서 발췌문을 확인하지 못했습니다.")
    if finding.measurement:
        cited = " ".join(source_text(item.quote) for item in finding.evidence)
        quoted_numbers = {n.replace(",", "") for n in _NUMBER.findall(cited)}
        values = {n.replace(",", "") for n in _NUMBER.findall(source_text(finding.measurement.value))}
        if not values or not values <= quoted_numbers:
            warnings.append("발췌에서 같은 수치를 확인하지 못했습니다.")
        if finding.measurement.unit:
            unit = source_text(finding.measurement.unit).casefold()
            if not re.search(r"(?<![A-Za-z])" + re.escape(unit) + r"(?![A-Za-z])", cited.casefold()):
                warnings.append("발췌에서 같은 단위를 확인하지 못했습니다.")
    return warnings


class AnalystAgent(BaseAgent):
    name = "analysis"

    def __init__(self, settings: Settings, event_handler=None):
        super().__init__(event_handler)
        self.settings = settings

    async def run(self, path: Path, *, paper_id: str | None = None, question: str = "",
                  task_ids: list[str] | None = None) -> PaperAnalysis:
        result = PaperAnalysis(paper_id=paper_id or path.stem, path=str(path),
                               task_ids=task_ids or [], status="unavailable",
                               unverified_kinds=list(FINDING_KINDS))
        await self.emit(AgentStatus.WORKING, f"원문 분석 중 · {path.name}")
        try:
            document = await asyncio.to_thread(read_pdf, path)
        except PaperReadError as exc:
            result.warnings.append(str(exc))
            await self.emit(AgentStatus.ERROR, str(exc))
            return result

        result.sha256, result.page_count = document.sha256, len(document.pages)
        result.pages_read = [i for i, page in enumerate(document.pages, 1) if page]
        if len(result.pages_read) < result.page_count:
            result.warnings.append("텍스트를 읽을 수 없는 페이지가 있습니다.")
        if self.settings.llm_provider != "ollama":
            result.warnings.append("Analysis에는 Ollama 설정이 필요합니다.")
            await self.emit(AgentStatus.ERROR, result.warnings[-1])
            return result

        from ollama import AsyncClient
        client = AsyncClient(host=self.settings.ollama_host, timeout=self.settings.llm_timeout)
        prompt = _PROMPT.read_text(encoding="utf-8")
        findings: dict[tuple, Finding] = {}
        windows = list(analysis_windows(document))
        clean = [page for pages, _ in windows for page in pages]
        tables = table_excerpts(document.pages, {page['page'] for page in clean})
        bank = source_bank(document, clean, source_text, tables)
        for kind in FINDING_KINDS:
            sources = focused_sources(bank, kind)
            if not sources:
                result.warnings.append(f"{kind}: 확인할 원문 근거가 없습니다.")
                continue
            pages = [{"page": item["page"], "text": item["text"]} for item in sources]
            evidence_pages = [{"page": i, "text": text}
                              for view in (document.pages, document.reading_order)
                              for i, text in enumerate(view, 1)]
            payload = json.dumps({"research_question": question, "sources": sources,
                                  "focus": {"kind": kind, "instruction": FOCUS[kind]}}, ensure_ascii=False)
            request = {
                "model": self.settings.llm_model,
                "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": payload}],
                "format": CitedAnalysis.model_json_schema(),
                "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 6000, "num_gpu": -1},
                "think": True, "stream": False,
            }
            call = LLMCallRecord(self.settings.llm_provider, self.settings.ollama_host,
                                 self.settings.llm_timeout, request)
            try:
                estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in prompt + payload)
                if estimated > 10_000:
                    raise ValueError("Analysis input exceeds the reserved context budget.")
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await client.chat(**request)
                call.response = response.model_dump(mode="json")
                draft = CitedAnalysis.model_validate_json(response.message.content)
                by_id = {item['id']: item for item in sources}
                if any(identifier not in by_id for item in draft.findings for identifier in item.source_ids):
                    raise ValueError("The model cited a source ID that was not supplied.")
                for cited in draft.findings:
                    entry = FindingDraft(**cited.model_dump(exclude={'source_ids'}), evidence=[
                        {'page': by_id[identifier]['page'], 'quote': by_id[identifier]['text']}
                        for identifier in dict.fromkeys(cited.source_ids)
                    ])
                    warnings = evidence_warnings(entry, evidence_pages)
                    key = (entry.kind, source_text(entry.claim).casefold(),
                           entry.measurement.model_dump_json() if entry.measurement else None)
                    previous = findings.get(key)
                    if previous is not None and previous.status == "evidence_matched":
                        continue
                    findings[key] = Finding(**entry.model_dump(),
                                            id=previous.id if previous else f"{result.paper_id}-{len(findings) + 1}",
                                            status="unverified" if warnings else "evidence_matched",
                                            warnings=warnings)
            except Exception as exc:
                call.error_type = type(exc).__name__
                result.warnings.append(f"PDF {pages[0]['page']}–{pages[-1]['page']}쪽 분석 실패 ({call.error_type}).")
            finally:
                result.calls.append({**asdict(call), "stage": "source_indexed_extraction", "focus": kind})
                await self.emit(AgentStatus.WORKING, f"{path.name} · {kind} · {len(result.calls)}개 분석 요청 완료")
        result.findings = list(findings.values())
        verified = {entry.kind for entry in result.findings if entry.status == "evidence_matched"}
        result.unverified_kinds = [kind for kind in FINDING_KINDS if kind not in verified]
        if result.findings:
            incomplete = result.warnings or result.unverified_kinds or any(f.warnings for f in result.findings)
            result.status = "partial" if incomplete else "complete"
        await self.emit(AgentStatus.ERROR if result.status == "unavailable" else AgentStatus.COMPLETED,
                        f"{path.name} · 근거 위치 확인 {sum(f.status == 'evidence_matched' for f in result.findings)}개")
        return result
