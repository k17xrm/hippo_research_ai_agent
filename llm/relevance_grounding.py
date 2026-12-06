"""Second-pass evidence audit plus extractive explanations and modality checks."""

import asyncio
from copy import deepcopy
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re

from config.settings import Settings
from llm.client import LLMCallRecord, chat
from schemas.relevance import GroundingDecision, GroundingResponse, PaperRelevance, RelevanceDecision, RelevanceLabel


MODALITIES = {
    'thermal_image': (
        r'열화상|적외선\s*(?:영상|이미지|카메라)|thermal\s+imag|infrared\s+(?:imag|camera|thermograph|vision)|thermograph'
        r'|\binfrared\s+hotspots?\b[^.!?]{0,80}\bimage\s+(?:statistics|features)\b'
    ),
    'image': r'이미지|영상|\bimag(?:e|es|ing|ery)\b|\bMRI\b|\bCT\b|radiograph|magnetic resonance|computed tomography',
    'sensor': r'센서|\bsensors?\b|thermocoupl|\bvoltage\b|\bcurrent\b|\btemperature\b|\bpressure\b|\bforce\b',
    'fusion': r'융합|다중\s*모달|multi[- ]?modal|\bfusion\b|\bfus(?:e[sd]?|ing)\b|\bintegrat\w*|\bcombin\w*|\bjoint\w*',
}


def required_modalities(task) -> list[str]:
    # A focused input task may compare against another signal without requiring
    # that signal as a joint input. Fusion tasks still require all named inputs.
    title_has_input = re.search(MODALITIES['thermal_image'] + '|' + MODALITIES['image'] + r'|센서|\bsensors?\b', task.title, re.I)
    title_is_fusion = re.search(r'융합|다중\s*모달|multi[- ]?modal|\bfusion\b', task.title, re.I)
    text = task.title if title_has_input and not title_is_fusion else task.title + ' ' + task.objective
    required = []
    if re.search(MODALITIES['thermal_image'], text, re.I):
        required.append('thermal_image')
    elif re.search(MODALITIES['image'], text, re.I):
        required.append('image')
    if re.search(r'센서|\bsensors?\b', text, re.I):
        required.append('sensor')
    if re.search(r'융합|다중\s*모달|multi[- ]?modal|\bfusion\b|데이터.{0,12}통합|통합.{0,12}(?:모델|데이터)', text, re.I):
        required.append('fusion')
    return required


def only_observes_trial(options: dict[str, str]) -> bool:
    abstract = ' '.join(text for identifier, text in options.items() if identifier.startswith('a'))
    imaging_mentions = [
        sentence for sentence in re.split(r'(?<=[.!?])\s+', abstract)
        if re.search(MODALITIES['thermal_image'], sentence, re.I)
    ]
    # An imaging instrument may be listed solely to observe the setup.
    observes_trial = r'\b(?:monitor(?:s|ed|ing)?|observ(?:e[sd]?|ing))\s+(?:the\s+|an?\s+)?(?:test|trial|experiment)s?[.!?]?$'
    return bool(imaging_mentions) and all(re.search(observes_trial, item, re.I) for item in imaging_mentions)


def source_block(options: dict[str, str], evidence_id: str, quote: str) -> str:
    selected = options.get(evidence_id)
    if not selected:
        raise ValueError('Evidence ID is not available for this candidate.')
    quote = ' '.join(quote.split())
    if quote in ' '.join(selected.split()):
        return evidence_id
    source = evidence_id[0]
    blocks = [(identifier, ' '.join(text.split()))
              for identifier, text in options.items() if identifier.startswith(source)]
    matches = [identifier for identifier, text in blocks if quote in text]
    if len(matches) == 1:
        return matches[0]
    if not matches and [identifier for identifier, _ in blocks] == [f'{source}{i}' for i in range(len(blocks))]:
        # Chunking inserts a space at word boundaries. Reconstruct this source only.
        text = ' '.join(block for _, block in blocks)
        start = text.find(quote)
        if start >= 0 and text.find(quote, start + 1) < 0:
            end = 0
            for identifier, block in blocks:
                end += len(block) + 1
                if start < end:
                    return identifier
    raise ValueError('Extracted fact is not a unique verbatim span of its source.')


def grounded_review(task, candidate: dict, decision: RelevanceDecision, verdict: GroundingDecision, model_id: str) -> PaperRelevance:
    options = {option['id']: option['text'] for option in candidate['evidence_options']}
    facts = []
    for fact in verdict.facts:
        identifier = source_block(options, fact.evidence_id, fact.quote)
        facts.append(fact.model_copy(update={'evidence_id': identifier}))
    label = verdict.label
    if label is RelevanceLabel.DIRECT and decision.label is not RelevanceLabel.DIRECT:
        label = RelevanceLabel.UNASSESSED  # a disagreement cannot silently promote a candidate
    if label is not RelevanceLabel.UNASSESSED and not facts:
        raise ValueError('An assessed label requires source-grounded facts.')
    corrected = label is not decision.label or not verdict.reason_supported
    if label is RelevanceLabel.DIRECT:
        abstract_facts = [fact for fact in facts if fact.evidence_id.startswith('a')]
        if not abstract_facts:
            raise ValueError('Direct relevance requires abstract evidence, not a title alone.')
        supported_text = ' '.join(fact.quote for fact in abstract_facts)
        required = required_modalities(task)
        missing = any(not re.search(MODALITIES[key], supported_text, re.I) for key in required)
        predicted_temperature_only = (
            'sensor' in required
            and re.search(r'\b(?:temperature\s+prediction|predicted\s+temperature|temperature\s+forecast)', supported_text, re.I)
            and not re.search(r'\bsensors?\b|measur|thermocouple|\b(?:voltage|pressure|current|force|strain|gas)\b', supported_text, re.I)
        )
        observes_only = 'thermal_image' in required and only_observes_trial(options)
        if missing or observes_only or predicted_temperature_only:
            label = RelevanceLabel.UNASSESSED if candidate['abstract_truncated'] else RelevanceLabel.BACKGROUND
            corrected = True
    lead = {
        RelevanceLabel.DIRECT: '과제에 직접 관련된 후보로 판정했습니다.',
        RelevanceLabel.BACKGROUND: '배경 후보입니다. 과제 필수조건의 근거는 충분하지 않습니다.',
        RelevanceLabel.EXCLUDED: '과제와의 불일치로 제외했습니다.',
        RelevanceLabel.UNASSESSED: '근거로 관련성을 확정하지 못했습니다.',
    }[label]
    quote = next((fact.quote for fact in facts if fact.kind == 'support'), facts[0].quote if facts else '')
    # Publish a fixed explanation and original excerpt, never the first pass's free claims.
    reason = lead + (f' 확인한 원문: “{quote}”' if quote else '')
    return PaperRelevance(task_id=task.id, label=label, reason=reason, evidence=quote, facts=facts,
                          method='model', model_id=model_id, abstract_truncated=candidate['abstract_truncated'],
                          grounding_status='corrected' if corrected else 'verified')


@dataclass
class GroundingResult:
    reviews: dict[str, PaperRelevance] = field(default_factory=dict)
    calls: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def expand_evidence_fragment(candidate: dict, evidence_id: str) -> tuple[dict, str] | None:
    """Join a short abstract fragment with adjacent text from the same paper."""
    options = candidate["evidence_options"]
    for index, option in enumerate(options):
        if option["id"] != evidence_id or not evidence_id.startswith("a"):
            continue
        neighbors = [pos for pos in (index - 1, index + 1)
                     if 0 <= pos < len(options) and options[pos]["id"].startswith("a")]
        neighbor = next((pos for pos in neighbors
                         if len(option["text"]) + len(options[pos]["text"]) < 1000), None)
        if neighbor is None:
            return None
        first, last = sorted((index, neighbor))
        combined = {"id": options[first]["id"], "text": " ".join(row["text"] for row in options[first:last + 1])}
        expanded = [*options[:first], combined, *options[last + 1:]]
        # Keep source-relative numbering sequential for exact cross-block validation.
        abstract_index = 0
        for position, row in enumerate(expanded):
            if row["id"].startswith("a"):
                expanded[position] = {**row, "id": f"a{abstract_index}"}
                abstract_index += 1
        return {**candidate, "evidence_options": expanded}, expanded[first]["id"]
    return None


async def verify_relevance(settings: Settings, question: str, task, candidates: list[dict],
                           decisions: dict[str, RelevanceDecision], *, allow_fragment_retry: bool = True) -> GroundingResult:
    result = GroundingResult()
    if not candidates:
        return result
    prompt = (Path(__file__).resolve().parents[1] / 'prompts/search_grounding.md').read_text(encoding='utf-8')
    payload = {'research_question': question, 'task': task.model_dump(), 'required_modalities': required_modalities(task),
               'candidates': candidates, 'proposed_decisions': [decisions[candidate['candidate_id']].model_dump(mode='json') for candidate in candidates]}
    schema = GroundingResponse.model_json_schema()
    estimated = sum(1.5 if ord(char) > 127 else 1 / 3 for char in prompt + json.dumps(payload, ensure_ascii=False) + json.dumps(schema))
    if estimated > 3000 and len(candidates) > 1:
        for candidate in candidates:
            child = await verify_relevance(settings, question, task, [candidate], decisions,
                                           allow_fragment_retry=allow_fragment_retry)
            result.reviews.update(child.reviews)
            result.calls.extend(child.calls)
            result.errors.extend(child.errors)
        return result
    request = {'model': settings.llm_model, 'messages': [{'role':'system','content':prompt},{'role':'user','content':json.dumps(payload,ensure_ascii=False)}],
               'format':schema,'options':{'temperature':0,'num_ctx':4096,'num_gpu':-1},'think':False,'stream':False}
    call = LLMCallRecord(settings.llm_provider, settings.llm_host, settings.llm_timeout, deepcopy(request))
    try:
        if estimated > 3000:
            raise ValueError('Grounding input exceeds the bounded context budget.')
        async with asyncio.timeout(settings.llm_timeout):
            response = await chat(settings, request)
        call.response = response.model_dump(mode='json')
        parsed = GroundingResponse.model_validate_json(response.message.content)
        by_id = {review.candidate_id: review for review in parsed.reviews}
        if len(by_id) != len(parsed.reviews) or set(by_id) != {candidate['candidate_id'] for candidate in candidates}:
            raise ValueError('Grounding IDs differ from the supplied candidates.')
        for candidate in candidates:
            identifier = candidate['candidate_id']
            try:
                result.reviews[identifier] = grounded_review(task, candidate, decisions[identifier], by_id[identifier], settings.llm_model)
            except (ValueError, TypeError):
                result.errors.append(f'{task.id}: source grounding failed for {identifier}')
                call.error_type = 'grounding_validation'
    except Exception as exc:
        call.error_type = type(exc).__name__
        result.errors.append(f'{task.id}: grounding review failed: {type(exc).__name__}')
    finally:
        result.calls.append({**asdict(call), 'stage':'grounding'})
    if allow_fragment_retry and call.error_type in (None, "grounding_validation"):
        for candidate in candidates:
            identifier = candidate["candidate_id"]
            decision = decisions[identifier]
            review = result.reviews.get(identifier)
            if (decision.label is not RelevanceLabel.DIRECT
                    or (review is not None and (review.label is not RelevanceLabel.UNASSESSED or review.facts))):
                continue
            context = expand_evidence_fragment(candidate, decision.evidence_id)
            if context is None:
                continue
            expanded, evidence_id = context
            retry = await verify_relevance(
                settings, question, task, [expanded],
                {identifier: decision.model_copy(update={"evidence_id": evidence_id})},
                allow_fragment_retry=False,
            )
            result.calls.extend({**record, "stage": "grounding_fragment_retry"} for record in retry.calls)
            result.errors.extend(retry.errors)
            reviewed = retry.reviews.get(identifier)
            if reviewed and reviewed.facts and reviewed.label is not RelevanceLabel.UNASSESSED:
                original = {option["id"]: option["text"] for option in candidate["evidence_options"]}
                try:
                    facts = [
                        fact.model_copy(update={"evidence_id": source_block(original, fact.evidence_id, fact.quote)})
                        for fact in reviewed.facts
                    ]
                except ValueError:
                    continue
                result.reviews[identifier] = reviewed.model_copy(update={"facts": facts})
    return result
