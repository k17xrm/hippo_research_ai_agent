"""Check research claims against fixed PDF sources and route corrections."""
# 한국어: 고정된 PDF 원문 대비 연구 주장을 검증하고 수정 조치를 라우팅하는 비평 에이전트.
import asyncio
from dataclasses import asdict
import json
from pathlib import Path
import re
import unicodedata

from agents.base import BaseAgent
from config.settings import Settings
from core.events import AgentStatus
from llm.client import LLMCallRecord, chat
from schemas.critic import CriticCase, CriticDraft, CriticResult
from tools.paper_reader import read_pdf

PROMPT = Path(__file__).resolve().parents[1] / 'prompts' / 'critic.md'
# 숫자 추출 정규식과 한국어→영어 용어 매핑(관련 페이지 선정용).
NUMBER = re.compile(r'(?<![\d.])\d+(?:[,.]\d+)*(?![\d.])')
TERMS = {
    '경보': ('warning', 'alarm', 'lead time'), '열폭주': ('thermal runaway', 'tr onset'),
    '과충전': ('overcharg',), '벤트': ('vent',), '가스': ('gas',),
    '전압': ('voltage',), '오경보': ('false alarm', 'false positive'),
    '정상 운행': ('field', 'real-world', 'normal operation'),
    '기계적 손상': ('mechanical', 'abuse'), '센서': ('sensor',),
    '융합': ('fusion', 'multimodal'), '프레임': ('frame',),
    '그림': ('figure', 'fig.'), '광전': ('photoelectric',),
}

# 인용문 대조용 정규화(NFKC + 공백 정리).
def source_text(value: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', value).split())

def select_pages(case: CriticCase, documents: dict, page_hints: dict[str, set[int]] | None = None) -> list[dict]:
    """Select relevant PDF pages without access to evaluation labels."""
    # 한국어: 평가 정답 라벨 없이 관련 페이지를 고른다. 숫자 일치 가중치 5 + 용어 빈도, 페이지당 상위 4쪽(쪽당 8,000자 제한).
    query = ' '.join(claim.text for claim in case.claims)
    numbers = {x for x in NUMBER.findall(query) if x not in {'0', '1', '2'}}
    terms = [word for korean, words in TERMS.items() if korean in query for word in words]
    selected = []
    page_hints = page_hints or {}
    for paper_id in case.paper_ids:
        document = documents[paper_id]
        pages = document.raw_order or document.reading_order or document.pages
        ranked = []
        for index, page in enumerate(pages, 1):
            low = page.casefold()
            score = 5 * sum(bool(re.search(r'(?<!\d)' + re.escape(n) + r'(?!\d)', page)) for n in numbers)
            score += sum(low.count(term) for term in terms)
            if index in page_hints.get(paper_id, set()):
                score += 100
            ranked.append((score, index, page))
        chosen = sorted(sorted(ranked, reverse=True)[:4], key=lambda row: row[1])
        selected.extend({'paper_id': paper_id, 'page': index, 'text': page[:8000]}
                        for _, index, page in chosen)
    return selected

def normalize_comparison_type(case: CriticCase, draft: CriticDraft) -> list[dict]:
    """Prefer an invalid cross-study comparison when the model itself describes one."""
    # 한국어: 모델 스스로 비교 불가 상황을 서술하면 invalid_cross_study_comparison으로 재분류한다.
    claims = {claim.claim_id: claim for claim in case.claims}
    changes = []
    for verdict in draft.verdicts:
        claim = claims[verdict.claim_id]
        reason = verdict.reason.casefold()
        if (verdict.error_type in {'unit_mismatch', 'endpoint_mismatch'}
                and len(set(claim.evidence_paper_ids)) > 1
                and re.search(r'보다|더\s+우수|compared|better|superior', claim.text, re.I)
                and re.search(r'different reference events|distinct metrics|incompatible|different conditions|비교.*불가', reason)):
            changes.append({'claim_id': verdict.claim_id, 'from': verdict.error_type,
                            'to': 'invalid_cross_study_comparison', 'basis': 'model reason identifies incompatible cross-study metrics'})
            verdict.error_type = 'invalid_cross_study_comparison'
    return changes

class CriticAgent(BaseAgent):
    name = 'critic'

    def __init__(self, settings: Settings, event_handler=None):
        super().__init__(event_handler)
        self.settings = settings

    async def run(self, case: CriticCase, pdf_paths: dict[str, Path], *,
                  expected_hashes: dict[str, str] | None = None,
                  page_hints: dict[str, set[int]] | None = None) -> CriticResult:
        await self.emit(AgentStatus.WORKING, f'주장 원문 검토 중 · {case.case_id}')
        # 사례가 지정한 PDF와 정확히 일치해야 한다.
        if set(case.paper_ids) != set(pdf_paths):
            raise ValueError('Provide exactly the PDFs named by the case.')
        # PDF 읽기는 스레드로 분리하고, 관련 페이지를 선정해 LLM 입력을 구성한다.
        documents = {pid: await asyncio.to_thread(read_pdf, path) for pid, path in pdf_paths.items()}
        if expected_hashes is not None and expected_hashes != {pid: doc.sha256 for pid, doc in documents.items()}:
            raise ValueError("PDF changed after Analysis.")
        sources = select_pages(case, documents, page_hints)
        payload = {'case': case.model_dump(), 'sources': sources}
        # temperature 0, think=True, CriticDraft JSON 스키마를 강제한다.
        request = {'model': self.settings.llm_model,
                   'messages': [{'role': 'system', 'content': PROMPT.read_text()},
                                {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                   'format': CriticDraft.model_json_schema(),
                   'options': {'temperature': 0, 'num_ctx': 32768, 'num_predict': 2500, 'num_gpu': -1},
                   'think': True, 'stream': False}
        record = LLMCallRecord(self.settings.llm_provider, self.settings.llm_host,
                               self.settings.llm_timeout, request)
        warnings = []
        try:
            async with asyncio.timeout(self.settings.llm_timeout):
                response = await chat(self.settings, request)
            record.response = response.model_dump(mode='json')
            draft = CriticDraft.model_validate_json(response.message.content)
            # 모든 주장에 정확히 하나의 판정이 있어야 한다.
            expected = {claim.claim_id for claim in case.claims}
            if len(draft.verdicts) != len(expected) or {v.claim_id for v in draft.verdicts} != expected:
                raise ValueError('Every claim must receive one verdict.')
            normalizations = normalize_comparison_type(case, draft)
            # 인용 검증: 없는 페이지이거나 인용문이 지정 페이지에 없으면 경고를 남긴다.
            for verdict in draft.verdicts:
                for evidence in verdict.evidence:
                    if evidence.paper_id not in documents or evidence.page > len(documents[evidence.paper_id].pages):
                        warnings.append(f'{verdict.claim_id}: 없는 원문 페이지를 인용했습니다.')
                        continue
                    doc = documents[evidence.paper_id]
                    if not any(source_text(evidence.quote) in source_text(view[evidence.page-1])
                               for view in (doc.pages, doc.reading_order, doc.raw_order) if view):
                        warnings.append(f'{verdict.claim_id}: 인용문이 지정 페이지에 없습니다.')
        except Exception as exc:
            record.error_type = type(exc).__name__
            await self.emit(AgentStatus.ERROR, f'Critic 실패 · {case.case_id}: {type(exc).__name__}')
            raise
        # 결과에 원문 해시(SHA-256)·경고·재분류 내역·호출 기록을 포함해 재현성을 보장한다.
        result = CriticResult(case_id=case.case_id, verdicts=draft.verdicts,
                              source_hashes={pid: doc.sha256 for pid, doc in documents.items()},
                              warnings=warnings, normalizations=normalizations, call=asdict(record))
        await self.emit(AgentStatus.COMPLETED, f'주장 검토 완료 · {case.case_id}')
        return result
