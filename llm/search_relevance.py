"""Bounded local-model review of title/abstract evidence, with conservative failure handling."""

import asyncio
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Protocol

from config.settings import Settings
from llm.client import SUPPORTED_PROVIDERS, LLMCallRecord, chat
from schemas.paper import Paper
from schemas.relevance import PaperRelevance, RelevanceDecision, RelevanceLabel, RelevanceResponse
from schemas.research import ResearchTask
from tools.search_constraints import SearchFilters, date_eligibility
from llm.relevance_grounding import verify_relevance


@dataclass
class RelevanceAssessment:
    papers: list[Paper]
    calls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class RelevanceAssessor(Protocol):
    async def assess(self, research_query: str, task: ResearchTask, papers: list[Paper], filters: SearchFilters) -> RelevanceAssessment: ...


def with_review(paper: Paper, review: PaperRelevance) -> Paper:
    return paper.model_copy(update={"relevance": [item for item in paper.relevance if item.task_id != review.task_id] + [review]})


def unassessed(paper: Paper, task_id: str, reason: str) -> Paper:
    return with_review(paper, PaperRelevance(task_id=task_id, reason=reason))


def normalized(text: str) -> str:
    return " ".join(text.split())


def evidence_blocks(text: str) -> list[str]:
    blocks, words = [], []
    for word in normalized(text).split():
        if words and (len(' '.join([*words, word])) > 160 or len(words) == 20):
            blocks.append(' '.join(words))
            words = []
        words.append(word[:160])
    if words:
        blocks.append(' '.join(words))
    return blocks


def candidate_input(paper: Paper, index: int) -> dict:
    options = [{'id': f't{i}', 'text': text} for i, text in enumerate(evidence_blocks(paper.title[:250]))]
    options += [{'id': f'a{i}', 'text': text} for i, text in enumerate(evidence_blocks(paper.abstract[:1800]))]
    return {'candidate_id': f'p{index}', 'title': paper.title[:250], 'evidence_options': options, 'abstract_truncated': len(paper.abstract) > 1800}


class OllamaRelevanceAssessor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()

    async def assess(self, research_query: str, task: ResearchTask, papers: list[Paper], filters: SearchFilters) -> RelevanceAssessment:
        # One local model/GPU: don't interleave or overwrite different tasks' call records.
        async with self._lock:
            return await self._assess(research_query, task, papers, filters)

    async def _assess(self, research_query, task, papers, filters):
        result = RelevanceAssessment(papers=[])
        pending = []
        for paper in papers:
            eligibility = date_eligibility(paper, filters)
            if eligibility == "out_of_scope":
                result.papers.append(with_review(paper, PaperRelevance(task_id=task.id, label=RelevanceLabel.EXCLUDED, reason="요청한 날짜 범위를 벗어난 출처 메타데이터입니다.", evidence=f"published_date={paper.published_date}; year={paper.year}", method="constraint")))
            elif eligibility == "unknown":
                result.papers.append(unassessed(paper, task.id, "날짜 정보가 부족해 요청한 기간에 포함되는지 확인하지 못했습니다."))
            elif not paper.abstract or not paper.abstract.strip():
                reason = "검색 응답에 초록이 없고, 추가 확보 시도 후에도 미확보 상태입니다." if paper.abstract_attempts else "검색 응답에 초록이 없어 과제와의 관련성을 검토하지 못했습니다."
                result.papers.append(unassessed(paper, task.id, reason))
            else:
                pending.append(paper)
        batches = [pending[offset:offset + 2] for offset in range(0, len(pending), 2)]
        for batch in batches:
            candidates = [candidate_input(paper, index) for index, paper in enumerate(batch)]
            payload = {"research_question": research_query, "task": task.model_dump(), "date_filters": filters.model_dump(mode="json"), "candidates": candidates}
            prompt = (Path(__file__).resolve().parents[1] / "prompts" / "search_relevance.md").read_text(encoding="utf-8")
            request = {"model": self.settings.llm_model, "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}], "format": RelevanceResponse.model_json_schema(), "options": {"temperature": 0, "num_ctx": 4096, "num_gpu": -1}, "think": False, "stream": False}
            text = prompt + json.dumps(payload, ensure_ascii=False) + json.dumps(request['format'])
            estimated_tokens = sum(1.5 if ord(char) > 127 else 1 / 3 for char in text)
            if estimated_tokens > 3000 and len(batch) > 1:
                # Preserve the full question and evidence while reviewing each paper.
                # Call the unlocked worker because assess() already holds the lock.
                for paper in batch:
                    child = await self._assess(research_query, task, [paper], filters)
                    result.papers.extend(child.papers)
                    result.calls.extend(child.calls)
                    result.errors.extend(child.errors)
                continue
            call = LLMCallRecord(self.settings.llm_provider, self.settings.llm_host, self.settings.llm_timeout, deepcopy(request))
            grounding_calls = []
            try:
                if self.settings.llm_provider not in SUPPORTED_PROVIDERS:
                    raise ValueError(f"Unsupported LLM provider: {self.settings.llm_provider}")
                # Keep enough space for the response; never silently truncate user/task context.
                if estimated_tokens > 3000:
                    raise ValueError("Review context exceeds the bounded input budget.")
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await chat(self.settings, request)
                call.response = response.model_dump(mode="json")
                payload_response = json.loads(response.message.content)
                decisions = payload_response.get('decisions') if isinstance(payload_response, dict) else None
                if not isinstance(decisions, list) or set(payload_response) != {'decisions'} or not all(isinstance(item, dict) and isinstance(item.get('candidate_id'), str) for item in decisions):
                    raise ValueError('Invalid relevance response structure.')
                by_id = {item['candidate_id']: item for item in decisions}
                if len(by_id) != len(decisions) or set(by_id) != {row['candidate_id'] for row in candidates}:
                    raise ValueError("Relevance decisions do not match the supplied candidate IDs.")
                checked = {}
                valid_decisions = {}
                for paper, candidate in zip(batch, candidates, strict=True):
                    try:
                        decision = RelevanceDecision.model_validate(by_id[candidate['candidate_id']])
                        options = {item['id']: item['text'] for item in candidate['evidence_options']}
                        if decision.label is not RelevanceLabel.UNASSESSED and decision.evidence_id not in options:
                            raise ValueError('The evidence ID does not exist in this candidate.')
                        valid_decisions[candidate['candidate_id']] = decision
                    except (ValueError, TypeError):
                        checked[candidate['candidate_id']] = unassessed(paper, task.id, '관련성 판정이나 근거 ID가 유효하지 않아 미검토로 보존했습니다.')
                        call.error_type = 'partial_decision_validation'
                        result.errors.append(f'{task.id}: invalid relevance decision for {candidate["candidate_id"]}')
                grounding = await verify_relevance(self.settings, research_query, task, [candidate for candidate in candidates if candidate['candidate_id'] in valid_decisions], valid_decisions)
                grounding_calls = grounding.calls
                result.errors.extend(grounding.errors)
                for paper, candidate in zip(batch, candidates, strict=True):
                    identifier = candidate['candidate_id']
                    if identifier not in checked:
                        review = grounding.reviews.get(identifier)
                        checked[identifier] = with_review(paper, review) if review else unassessed(paper, task.id, '관련성 설명의 원문 근거를 검증하지 못해 미검토로 보존했습니다.')
                    result.papers.append(checked[identifier])
            except Exception as exc:
                call.error_type = type(exc).__name__
                message = f"{task.id}: relevance candidates {[row['candidate_id'] for row in candidates]}: {type(exc).__name__}"
                result.errors.append(message)
                result.papers.extend(unassessed(paper, task.id, "관련성 검토 실패: 미검토 상태로 보존했습니다.") for paper in batch)
            finally:
                result.calls.append({**asdict(call), 'stage':'assessment'})
                result.calls.extend(grounding_calls)
        return result
