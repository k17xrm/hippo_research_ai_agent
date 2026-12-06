"""Read a paper, extract findings, and check their source text."""
# 한국어: 논문을 읽어 발견(finding)을 추출하고 원문 대조로 검증하는 분석 에이전트.

import asyncio
from dataclasses import asdict
from decimal import Decimal
import json
from pathlib import Path
import re
import textwrap
import unicodedata

from agents.base import BaseAgent
from config.settings import Settings
from core.events import AgentStatus
from llm.client import SUPPORTED_PROVIDERS, LLMCallRecord, chat
from llm.analysis_evidence import source_bank, focused_sources, section_model, section_findings, dossier_model, review_sources, aligned_table_sources
from schemas.analysis import FINDING_KINDS, Finding, FindingDraft, PaperAnalysis
from tools.paper_reader import PaperReadError, read_pdf
from tools.analysis_facts import reconcile_source_facts


# 프롬프트 경로, 페이지 그룹 상한(12,000자), 숫자·참고문헌·부록 인식 정규식.
_PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "analyst.md"
_PAGE_GROUP_LIMIT = 12_000
_NUMBER = re.compile(r"(?<![\d.])[+-]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?(?![\d.])")
_REFERENCES = re.compile(r"(?:\d+\.?\s+)?(?:references|bibliography)", re.I)
_APPENDIX = re.compile(r"(?:appendix\b|supplementary materials?\b)", re.I)


# 인용문 대조용 정규화: NFKC + 공백 정리.
def source_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


# 참고문헌 구간을 건너뛰고(부록 머리글에서 재개), 페이지를 상한자 그룹으로 묶는다.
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
# 한국어: 집중 추출 패스는 작은 페이지 그룹에서 설정↔결과 연결이 끊기는 것을 막기 위해 전체 논문 맥락을 공유한다.
# 벤치마크 필드나 논문 특정 값은 사용하지 않는다(평가 오염 방지).
FOCUS = {
    "method": "Describe the complete pipeline and how input channels/intermediate representations are combined.",
    "data": "Describe the experimental population, setup/trigger, raw counts, analysis subsets and exclusions together.",
    "evaluation": "Describe the full validation protocol and EACH test condition with its timing comparator/event, target horizon and split unit.",
    "result": "Extract the key own-study results with SAME-stage baseline means and condition-specific timing, event references and units.",
    "limitation": "Identify stated limits and the demonstrated experimental scope of key results; distinguish measured evidence from untested generalization.",
}


# 표 머리글(TABLE/Table) 주변 30줄을 발췌하되 총 8,000자 예산을 넘지 않는다.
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


# 분석 창: 읽기 순서 페이지를 54,000자 그룹으로 나누고 표 발췌를 붙인다.
def analysis_windows(document):
    primary = document.reading_order or document.pages
    for pages in page_groups(primary, limit=54_000):
        tables = table_excerpts(document.pages, {p["page"] for p in pages})
        yield pages, tables


# 단위 별칭 사전(s/sec/seconds 등) — 단위 대조용.
_UNIT_ALIASES = {
    's': ('s', 'sec', 'second', 'seconds'),
    'min': ('min', 'minute', 'minutes'),
    'h': ('h', 'hr', 'hour', 'hours'),
    'frames': ('frame', 'frames'),
    '%': ('%', 'percent'),
}


# 텍스트에서 숫자를 Decimal로 추출한다(천단위 쉼표 제거).
def numeric_values(text: str) -> set[Decimal]:
    return {Decimal(value.replace(',', '')) for value in _NUMBER.findall(source_text(text))}


# 인용문 안에 단위(별칭 포함)가 단어 경계로 실제 존재하는지 확인한다.
def unit_in_quote(unit: str, text: str) -> bool:
    unit = source_text(unit).casefold()
    aliases = next((values for values in _UNIT_ALIASES.values() if unit in values), (unit,))
    return any(re.search(r'(?<![A-Za-z])' + re.escape(alias) + r'(?![A-Za-z])', text.casefold())
               for alias in aliases)


def scrub_source_ids(value, known):
    """Return the raw draft JSON with unsupplied IDs removed from every ``source_ids`` list."""
    # 한국어: 제공되지 않은 source ID를 원본 draft JSON의 모든 source_ids 목록에서 제거한다.
    if isinstance(value, dict):
        return {key: ([i for i in item if i in known] if key == 'source_ids' and isinstance(item, list)
                      else scrub_source_ids(item, known)) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub_source_ids(item, known) for item in value]
    return value


def drop_unsupplied_sources(draft, by_id):
    """Remove cited IDs that were never supplied; drop findings left without any source.

    One mistyped ID (e.g. p3-b30 for p2-b30) must not discard every finding in a section,
    but an invented ID is never mapped to a real excerpt either.
    """
    # 한국어: 제공되지 않은 인용 ID는 제거하고, 근거가 하나도 남지 않은 발견은 폐기한다.
    # 오타 ID 하나(p3-b30 vs p2-b30)가 섹션 전체를 폐기시켜서는 안 되지만, 지어낸 ID는 실제 발췌에 절대 매핑하지 않는다.
    kept, unknown = [], set()
    for cited in draft:
        valid = [i for i in cited.source_ids if i in by_id]
        unknown.update(i for i in cited.source_ids if i not in by_id)
        if valid:
            kept.append(cited if len(valid) == len(cited.source_ids)
                        else cited.model_copy(update={'source_ids': valid}))
    return kept, sorted(unknown)


# 근거 경고 3종: 발췌문이 해당 페이지에 없음 / 측정 수치가 인용문에 없음 / 단위가 인용문에 없음.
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
        quoted_numbers = numeric_values(cited)
        values = numeric_values(finding.measurement.value)
        if not values or not values <= quoted_numbers:
            warnings.append("발췌에서 같은 수치를 확인하지 못했습니다.")
        if finding.measurement.unit:
            if not unit_in_quote(finding.measurement.unit, cited):
                warnings.append("발췌에서 같은 단위를 확인하지 못했습니다.")
    return warnings


class AnalystAgent(BaseAgent):
    name = "analysis"

    def __init__(self, settings: Settings, event_handler=None):
        super().__init__(event_handler)
        self.settings = settings

    async def run(self, path: Path, *, paper_id: str | None = None, question: str = "",
                  task_ids: list[str] | None = None) -> PaperAnalysis:
        # 기본 상태는 unavailable. PDF를 못 읽으면 경고만 남기고 반환한다.
        result = PaperAnalysis(paper_id=paper_id or path.stem, path=str(path),
                               task_ids=task_ids or [], status="unavailable",
                               unverified_kinds=list(FINDING_KINDS))
        await self.emit(AgentStatus.WORKING, f"원문 분석 중 · {path.name}")
        # PDF 읽기는 스레드로 분리해 이벤트 루프를 막지 않는다.
        try:
            document = await asyncio.to_thread(read_pdf, path)
        except PaperReadError as exc:
            result.warnings.append(str(exc))
            await self.emit(AgentStatus.ERROR, str(exc))
            return result

        result.sha256, result.page_count = document.sha256, len(document.pages)
        result.pages_read = [i for i, page in enumerate(document.pages, 1) if page]
        # 텍스트를 읽지 못한 페이지가 있으면 경고로 기록한다.
        if len(result.pages_read) < result.page_count:
            result.warnings.append("텍스트를 읽을 수 없는 페이지가 있습니다.")
        if self.settings.llm_provider not in SUPPORTED_PROVIDERS:
            result.warnings.append(f"지원하지 않는 LLM 제공자입니다: {self.settings.llm_provider}")
            await self.emit(AgentStatus.ERROR, result.warnings[-1])
            return result

        prompt = _PROMPT.read_text(encoding="utf-8")
        findings: dict[tuple, Finding] = {}
        # 분석 창과 표 발췌로 원문 근거 뱅크(source_bank)를 구성한다.
        windows = list(analysis_windows(document))
        clean = [page for pages, _ in windows for page in pages]
        tables = table_excerpts(document.pages, {page['page'] for page in clean})
        bank = source_bank(document, clean, source_text, tables)
        draft_sections = {}
        # 종류별(method/data/evaluation/result/limitation) 집중 소스를 선정해 추출을 요청한다.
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
                "format": section_model(kind).model_json_schema(),
                "options": {"temperature": 0, "num_ctx": 24576, "num_predict": 6000, "num_gpu": -1},
                "think": True, "stream": False,
            }
            call = LLMCallRecord(self.settings.llm_provider, self.settings.llm_host,
                                 self.settings.llm_timeout, request)
            try:
                # 입력 토큰을 추정(비ASCII 1.5자/토큰)해 예약 컨텍스트 예산(17,000) 초과 시 거부한다.
                estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in prompt + payload)
                if estimated > 17_000:
                    raise ValueError("Analysis input exceeds the reserved context budget.")
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await chat(self.settings, request)
                call.response = response.model_dump(mode="json")
                # LLM 응답을 파싱하고, 인용한 source_ids를 실제 제공 소스와 대조한다.
                draft = section_findings(kind, response.message.content)
                by_id = {item['id']: item for item in sources}
                draft, unknown = drop_unsupplied_sources(draft, by_id)
                if unknown:
                    result.warnings.append(f"{kind}: 제공하지 않은 원문 ID {len(unknown)}개를 근거에서 제외했습니다.")
                draft_sections[kind] = scrub_source_ids(json.loads(response.message.content), by_id)
                # source_id를 실제 페이지·발췌문으로 변환해 evidence를 구성한다(모델이 원문을 다시 쓰지 못하게 함).
                for cited in draft:
                    entry = FindingDraft(**cited.model_dump(exclude={'source_ids'}), evidence=[
                        {'page': by_id[identifier]['page'], 'quote': by_id[identifier]['text']}
                        for identifier in dict.fromkeys(cited.source_ids)
                    ])
                    warnings = evidence_warnings(entry, evidence_pages)
                    # 같은 주장+측정값 중복은 병합하되, 이미 근거 확인된 항목은 유지한다.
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
        # 5개 종류가 모두 초안이면 analyst_review.md 프롬프트로 원문 일관성 재검토를 수행한다.
        if len(draft_sections) == len(FINDING_KINDS):
            audit_prompt = _PROMPT.with_name('analyst_review.md').read_text()
            sources = review_sources(bank + aligned_table_sources(document, source_text), draft_sections)
            audit_payload = json.dumps({'research_question': question, 'sources': sources,
                                        'draft': draft_sections, 'focus': {'kind': 'consistency_review'}}, ensure_ascii=False)
            request = {
                'model': self.settings.llm_model,
                'messages': [{'role': 'system', 'content': audit_prompt}, {'role': 'user', 'content': audit_payload}],
                'format': dossier_model().model_json_schema(),
                'options': {'temperature': 0, 'num_ctx': 32768, 'num_predict': 10000, 'num_gpu': -1},
                'think': True, 'stream': False,
            }
            call = LLMCallRecord(self.settings.llm_provider, self.settings.llm_host,
                                 self.settings.llm_timeout, request)
            try:
                # 재검토 입력도 토큰 예산(21,000)을 넘으면 거부한다.
                estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in audit_prompt + audit_payload)
                if estimated > 21_000:
                    raise ValueError('Source review exceeds the reserved context budget.')
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await chat(self.settings, request)
                call.response = response.model_dump(mode='json')
                reviewed = dossier_model().model_validate_json(response.message.content)
                by_id = {item['id']: item for item in sources}
                audited = {}
                for kind in FINDING_KINDS:
                    reviewed_draft, unknown = drop_unsupplied_sources(
                        section_findings(kind, getattr(reviewed, kind).model_dump_json()), by_id)
                    if unknown:
                        result.warnings.append(f'{kind} 재검토: 제공하지 않은 원문 ID {len(unknown)}개를 근거에서 제외했습니다.')
                    for cited in reviewed_draft:
                        entry = FindingDraft(**cited.model_dump(exclude={'source_ids'}), evidence=[
                            {'page': by_id[i]['page'], 'quote': by_id[i]['text'], 'locator': by_id[i].get('table_label')}
                            for i in dict.fromkeys(cited.source_ids)
                        ])
                        warnings = evidence_warnings(entry, [{'page': i, 'text': text}
                            for view in (document.pages, document.reading_order)
                            for i, text in enumerate(view, 1)])
                        key = (entry.kind, source_text(entry.claim).casefold(),
                               entry.measurement.model_dump_json() if entry.measurement else None)
                        audited[key] = Finding(**entry.model_dump(), id=f'{result.paper_id}-{len(audited) + 1}',
                                               status='unverified' if warnings else 'evidence_matched', warnings=warnings)
                findings = audited
            except Exception as exc:
                call.error_type = type(exc).__name__
                result.warnings.append(f'원문 일관성 재검토 실패 ({call.error_type}).')
            finally:
                result.calls.append({**asdict(call), 'stage': 'source_consistency_review'})

        # 원문 사실 대조(reconcile_source_facts) 후 대조된 항목의 근거 경고를 재검증한다.
        result.findings = list(findings.values())
        result = reconcile_source_facts(result, document)
        source_ids = {item['finding_id'] for item in result.source_reconciliation
                      if item['action'] in {'source_fact', 'table_reconciled'}}
        all_source_pages = [{'page': i, 'text': text}
                            for view in (document.pages, document.reading_order, document.raw_order)
                            for i, text in enumerate(view, 1)]
        for entry in result.findings:
            if entry.id in source_ids:
                warnings = evidence_warnings(entry, all_source_pages)
                if warnings:
                    entry.status = 'unverified'
                    entry.warnings.extend(warnings)
        # 근거 확인된 종류를 집계해 미검증 종류 목록을 갱신한다.
        verified = {entry.kind for entry in result.findings if entry.status == "evidence_matched"}
        result.unverified_kinds = [kind for kind in FINDING_KINDS if kind not in verified]
        # 경고·미검증 종류·발견별 경고가 남아 있으면 partial, 아니면 complete.
        if result.findings:
            incomplete = result.warnings or result.unverified_kinds or any(f.warnings for f in result.findings)
            result.status = "partial" if incomplete else "complete"
        await self.emit(AgentStatus.ERROR if result.status == "unavailable" else AgentStatus.COMPLETED,
                        f"{path.name} · 근거 위치 확인 {sum(f.status == 'evidence_matched' for f in result.findings)}개")
        return result
