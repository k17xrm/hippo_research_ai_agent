"""Task-level, source-grounded selection of complementary literature candidates."""

import asyncio
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import hashlib
import json
import re
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from config.settings import Settings
from llm.client import LLMCallRecord
from llm.relevance_grounding import MODALITIES, only_observes_trial, required_modalities
from schemas.paper import Paper
from schemas.relevance import RelevanceLabel
from schemas.research import ResearchTask


class RankedCandidate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    candidate_id: str
    evidence_id: str
    reason: str = Field(min_length=1, max_length=240)
    coverage_axis: str


class RankingResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ranked: list[RankedCandidate] = Field(min_length=1, max_length=10)
    coverage_axes: list[str] = Field(min_length=1, max_length=6)


@dataclass
class RankingResult:
    papers: list[Paper]
    calls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    method: str = 'legacy'


class PaperRanker(Protocol):
    async def rank(self, question: str, task: ResearchTask, papers: list[Paper]) -> RankingResult: ...


def ranking_candidate(paper: Paper, index: int) -> dict:
    abstract = ' '.join((paper.abstract or '').split())
    evidence = [{'id': 'a0', 'text': abstract[:1100]}] if abstract else []
    quotes = []
    for review in paper.relevance:
        for fact in review.facts:
            quote = ' '.join(fact.quote.split())
            if quote in abstract and quote not in abstract[:1100] and quote not in quotes:
                quotes.append(quote)
    evidence.extend({'id': f'v{i}', 'text': quote} for i, quote in enumerate(quotes[:2]))
    return {'candidate_id': f'c{index}', 'title': paper.title[:250], 'evidence': evidence}


def supports_inputs(paper: Paper, required: list[str]) -> bool:
    text = ' '.join((paper.abstract or '').split())
    return all(re.search(MODALITIES[key], text, re.I) for key in required) and not (
        'thermal_image' in required and only_observes_trial({'a0': text})
    )


class OllamaEvidenceRanker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()

    async def rank(self, question: str, task: ResearchTask, papers: list[Paper]) -> RankingResult:
        async with self._lock:
            return await self._rank(question, task, papers)

    async def _rank(self, question: str, task: ResearchTask, papers: list[Paper]) -> RankingResult:
        result = RankingResult(papers=list(papers))
        eligible = [paper for paper in papers if paper.relevance_label is not RelevanceLabel.EXCLUDED]
        required = required_modalities(task)
        if set(required) & {'thermal_image', 'image'}:
            matched = [paper for paper in eligible if supports_inputs(paper, required)]
            if not matched:
                return result
            if len(matched) <= 10:
                identities = {(paper.source, paper.source_id) for paper in matched}
                result.papers = matched + [paper for paper in papers if (paper.source, paper.source_id) not in identities]
                result.method = 'input_coverage'
                return result
            eligible = matched
        if len(eligible) <= 10:
            return result
        # Remove old label/date ordering as a source of positional preference.
        eligible = sorted(eligible, key=lambda paper: hashlib.sha256(
            f'{task.id}:{paper.doi or paper.arxiv_id or paper.title}'.encode()
        ).hexdigest())
        candidates = [ranking_candidate(paper, index) for index, paper in enumerate(eligible)]
        prompt = (Path(__file__).resolve().parents[1] / 'prompts/search_ranking.md').read_text()
        payload = {'research_question': question, 'task': task.model_dump(),
                   'select_count': 10, 'candidates': candidates}
        request = {
            'model': self.settings.llm_model,
            'messages': [{'role': 'system', 'content': prompt},
                         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
            'format': RankingResponse.model_json_schema(),
            'options': {'temperature': 0, 'num_ctx': 16384, 'num_gpu': -1},
            'think': False, 'stream': False,
        }
        call = LLMCallRecord(self.settings.llm_provider, self.settings.ollama_host,
                             self.settings.llm_timeout, deepcopy(request))
        try:
            if self.settings.llm_provider != 'ollama':
                raise ValueError('Evidence ranking requires Ollama.')
            text = prompt + json.dumps(payload, ensure_ascii=False) + json.dumps(request['format'])
            estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in text)
            if estimated > 14000:
                raise ValueError('Ranking input exceeds the context budget.')
            from ollama import AsyncClient
            async with asyncio.timeout(self.settings.llm_timeout):
                response = await AsyncClient(host=self.settings.ollama_host, timeout=self.settings.llm_timeout).chat(**request)
            call.response = response.model_dump(mode='json')
            parsed = RankingResponse.model_validate_json(response.message.content)
            by_id = {candidate['candidate_id']: (paper, candidate)
                     for paper, candidate in zip(eligible, candidates, strict=True)}
            ids = [item.candidate_id for item in parsed.ranked]
            if len(ids) != 10 or len(set(ids)) != 10 or not set(ids) <= set(by_id):
                raise ValueError('Ranking must select ten distinct supplied candidate IDs.')
            axes = set(parsed.coverage_axes)
            if len(axes) != len(parsed.coverage_axes) or {item.coverage_axis for item in parsed.ranked} != axes:
                raise ValueError('Every declared investigation axis needs a selected paper.')
            selected = []
            for item in parsed.ranked:
                paper, candidate = by_id[item.candidate_id]
                options = {row['id']: row['text'] for row in candidate['evidence']}
                if item.evidence_id not in options or not options[item.evidence_id]:
                    raise ValueError('Ranked candidate requires an existing source excerpt.')
                selected.append(paper)
            identities = {(paper.source, paper.source_id) for paper in selected}
            result.papers = selected + [paper for paper in papers if (paper.source, paper.source_id) not in identities]
            result.method = 'llm_coverage'
        except Exception as exc:
            call.error_type = type(exc).__name__
            result.errors.append(f'{task.id}: evidence ranking failed: {type(exc).__name__}')
        result.calls.append({**asdict(call), 'stage': 'ranking'})
        return result
