"""Evidence utility scoring and diversity-aware task-level literature ranking."""

import asyncio
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from config.settings import Settings
from llm.client import LLMCallRecord
from llm.relevance_grounding import MODALITIES, only_observes_trial, required_modalities
from schemas.paper import Paper
from schemas.relevance import RelevanceLabel
from schemas.research import ResearchTask


class ScoredCandidate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    candidate_id: str
    evidence_id: str
    utility: int = Field(ge=0, le=4)
    study_role: Literal['comparison', 'dataset', 'method', 'review', 'background']
    reason: str = Field(min_length=1, max_length=160)


class RankingResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')
    judgments: list[ScoredCandidate] = Field(min_length=1, max_length=4)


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
    evidence = [{'id': 'a0', 'text': abstract[:1800]}] if abstract else []
    return {'candidate_id': f'c{index}', 'title': paper.title[:250], 'evidence': evidence}



# Positive evidence of measured, non-imaging streams. A temperature prediction,
# ambient simulation temperature or pressure packaging alone is not a sensor input.
MEASURED_SENSOR_PATTERN = (
    r'\bsensors?\b|thermocoupl|resistance temperature detect'
    r'|electrochemical (?:diagnostic|impedance|gas)|\bstrain\b|\bvoltage\b|\bforce\b'
    r'|\bacoustic emissions?\b|residual monitoring|scalar temperature'
    r'|temperature (?:measurements?|signals?)'
)


def supports_inputs(paper: Paper, required: list[str]) -> bool:
    text = ' '.join((paper.abstract or '').split())
    return all(re.search(MEASURED_SENSOR_PATTERN if key == 'sensor' else MODALITIES[key], text, re.I) for key in required) and not (
        'thermal_image' in required and only_observes_trial({'a0': text})
    )


def comparison_anchor(candidate: dict) -> str | None:
    """Return source text supporting a comparative or sim/experiment reference."""
    text = ' '.join(item['text'] for item in candidate['evidence'])
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if re.search(r'\bcompar(?:e[sd]?|ing|ison)\b|\bagainst\b|\bbaseline\b|\breference\b', sentence, re.I):
            return sentence
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if re.search(r'\bsimulations?\b.{0,80}\b(?:and|with|against)\b.{0,40}\bexperimental\b', sentence, re.I):
            return sentence
    return None


def diverse_selection(candidates: list[dict], judgments: dict[str, ScoredCandidate]) -> list[str]:
    """MMR with fixed lambda=0.8, using title TF-IDF only for redundancy."""
    counts = [Counter(re.findall(r'[a-z0-9]+', item['title'].casefold())) for item in candidates]
    frequency = Counter(term for document in counts for term in document)
    vectors = []
    for document in counts:
        vector = {term: count * (1 + math.log((1 + len(counts)) / (1 + frequency[term])))
                  for term, count in document.items()}
        length = math.sqrt(sum(value * value for value in vector.values())) or 1
        vectors.append({term: value / length for term, value in vector.items()})
    chosen, remaining = [], list(range(len(candidates)))
    while remaining and len(chosen) < 10:
        def score(index: int) -> tuple[float, int]:
            judgment = judgments[candidates[index]['candidate_id']]
            relevance = judgment.utility / 4 + 0.08 * (judgment.study_role in {'comparison', 'dataset'})
            if candidates[index].get('source_comparison'):
                relevance = max(relevance, 1.08)
            similarity = max((sum(value * vectors[previous].get(term, 0)
                                  for term, value in vectors[index].items()) for previous in chosen), default=0)
            return 0.8 * relevance - 0.2 * similarity, -index
        winner = max(remaining, key=score)
        chosen.append(winner)
        remaining.remove(winner)
    return [candidates[index]['candidate_id'] for index in chosen]


class OllamaEvidenceRanker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()

    async def rank(self, question: str, task: ResearchTask, papers: list[Paper]) -> RankingResult:
        async with self._lock:
            return await self._rank(question, task, papers)

    async def _rank(self, question: str, task: ResearchTask, papers: list[Paper]) -> RankingResult:
        result = RankingResult(papers=list(papers))
        eligible = [paper for paper in papers if paper.relevance_label is not RelevanceLabel.EXCLUDED and paper.abstract]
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
        eligible = sorted(eligible, key=lambda paper: hashlib.sha256(
            f'{task.id}:{paper.doi or paper.arxiv_id or paper.title}'.encode()
        ).hexdigest())
        candidates = [ranking_candidate(paper, index) for index, paper in enumerate(eligible)]
        prompt = (Path(__file__).resolve().parents[1] / 'prompts/search_ranking.md').read_text()
        judgments = {}
        for offset in range(0, len(candidates), 1):
            batch = candidates[offset:offset + 1]
            payload = {'research_context': question, 'current_task': {'objective': task.objective}, 'primary_inputs': required, 'candidates': batch}
            schema = RankingResponse.model_json_schema()
            schema['properties']['judgments'].update(minItems=len(batch), maxItems=len(batch))
            schema['$defs']['ScoredCandidate']['properties']['candidate_id']['enum'] = [item['candidate_id'] for item in batch]
            schema['$defs']['ScoredCandidate']['properties']['evidence_id']['enum'] = ['a0']
            request = {
                'model': self.settings.llm_model,
                'messages': [{'role': 'system', 'content': prompt},
                             {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
                'format': schema, 'options': {'temperature': 0, 'num_ctx': 8192, 'num_gpu': -1},
                'think': True, 'stream': False,
            }
            call = LLMCallRecord(self.settings.llm_provider, self.settings.ollama_host,
                                 self.settings.llm_timeout, deepcopy(request))
            try:
                if self.settings.llm_provider != 'ollama':
                    raise ValueError('Evidence ranking requires Ollama.')
                text = prompt + json.dumps(payload, ensure_ascii=False) + json.dumps(schema)
                estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in text)
                if estimated > 6500:
                    raise ValueError('Ranking input exceeds the context budget.')
                from ollama import AsyncClient
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await AsyncClient(host=self.settings.ollama_host, timeout=self.settings.llm_timeout).chat(**request)
                call.response = response.model_dump(mode='json')
                parsed = RankingResponse.model_validate_json(response.message.content)
                by_id = {item.candidate_id: item for item in parsed.judgments}
                if len(by_id) != len(parsed.judgments) or set(by_id) != {item['candidate_id'] for item in batch}:
                    raise ValueError('Scoring must cover each supplied candidate exactly once.')
                for candidate in batch:
                    judgment = by_id[candidate['candidate_id']]
                    options = {item['id']: item['text'] for item in candidate['evidence']}
                    if judgment.evidence_id not in options or not options[judgment.evidence_id]:
                        raise ValueError('Scoring requires an existing source excerpt.')
                judgments.update(by_id)
            except Exception as exc:
                call.error_type = type(exc).__name__
                result.errors.append(f'{task.id}: ranking batch {offset + 1} failed: {type(exc).__name__}')
            result.calls.append({**asdict(call), 'stage': 'ranking_score'})
            if result.errors:
                return result
        if re.search(r'비교|\bcompar|\bbaseline|\breference', task.objective, re.I):
            for candidate, call in zip(candidates, result.calls, strict=True):
                anchor = comparison_anchor(candidate)
                if anchor and judgments[candidate['candidate_id']].utility > 0:
                    candidate['source_comparison'] = anchor
                    call['selection_anchor'] = anchor
        selection_candidates = candidates
        if 'sensor' in required and not set(required) & {'thermal_image', 'image'}:
            supported = [candidate for candidate, paper in zip(candidates, eligible, strict=True)
                         if supports_inputs(paper, required)]
            if supported:
                selection_candidates = supported
        selected = diverse_selection(selection_candidates, judgments)
        by_id = {candidate['candidate_id']: paper for candidate, paper in zip(candidates, eligible, strict=True)}
        chosen = [by_id[identifier] for identifier in selected]
        identities = {(paper.source, paper.source_id) for paper in chosen}
        result.papers = chosen + [paper for paper in papers if (paper.source, paper.source_id) not in identities]
        result.method = 'evidence_utility_mmr'
        return result
