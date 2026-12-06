"""Regression cases for unsupported modality claims and genuine source excerpts."""
import pytest

from llm.relevance_grounding import grounded_review, source_block
from llm.search_relevance import candidate_input
from schemas.paper import Paper
from schemas.relevance import GroundingDecision, RelevanceDecision, RelevanceLabel
from schemas.research import ResearchTask
from ui.search_results import review_statistics


def sensor_paper():
    return Paper(source='crossref', source_id='fixture', title='Battery thermal runaway detection',
                 abstract='A GRU model combines temperature and pressure sensor data for battery thermal runaway detection.',
                 search_query='fixture')


def verdict(quote, label=RelevanceLabel.DIRECT):
    return GroundingDecision(candidate_id='p0', reason_supported=True,
                             label=label, facts=[{'kind':'input', 'evidence_id':'a0', 'quote':quote}])


def test_valid_evidence_id_cannot_support_invented_thermal_image_claim():
    paper = sensor_paper()
    task = ResearchTask(id='fusion', title='열화상 이미지와 센서 융합', objective='배터리 열폭주 예측 모델 조사')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='열화상 이미지와 센서 융합', evidence_id='a0')
    review = grounded_review(task, candidate_input(paper, 0), decision, verdict(paper.abstract), 'fixture')
    assert review.label is RelevanceLabel.BACKGROUND
    assert review.grounding_status == 'corrected'
    assert review.reason.startswith('배경 후보입니다.')
    assert decision.reason not in review.reason
    assert review.evidence == paper.abstract


def test_sensor_task_is_not_forced_to_satisfy_thermal_image_requirement():
    paper = sensor_paper()
    task = ResearchTask(id='sensor', title='센서 기반 상태 감지', objective='배터리 열폭주 감지 방법 조사')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='센서 기반 감지', evidence_id='a0')
    review = grounded_review(task, candidate_input(paper, 0), decision, verdict(paper.abstract), 'fixture')
    assert review.label is RelevanceLabel.DIRECT
    assert review.grounding_status == 'verified'


@pytest.mark.parametrize(('description', 'expected'), [
    ('infrared hotspot dynamics and image statistics', RelevanceLabel.DIRECT),
    ('infrared gas absorption intensity', RelevanceLabel.BACKGROUND),
])
def test_fusion_guard_recognizes_thermal_image_features_but_not_ir_gas_measurement(description, expected):
    abstract = f'A warning classifier combines {description} with temperature and pressure sensor signals.'
    paper = sensor_paper().model_copy(update={'abstract': abstract})
    task = ResearchTask(id='fusion', title='열화상 이미지와 센서 융합', objective='배터리 열폭주 예측')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='열화상과 센서 결합', evidence_id='a0')
    candidate = candidate_input(paper, 0)
    excerpt = next(option for option in candidate['evidence_options'] if option['id'] == 'a0')
    review = grounded_review(task, candidate, decision, verdict(excerpt['text']), 'fixture')
    assert review.label is expected


@pytest.mark.parametrize(('camera_role', 'expected'), [
    ('monitor the test.', RelevanceLabel.BACKGROUND),
    ('monitor the cells to compare spatial temperature changes.', RelevanceLabel.DIRECT),
])
def test_camera_observation_alone_does_not_support_an_imaging_task(camera_role, expected):
    abstract = f'A methane sensor detects outgassing. A video camera and an infrared thermal imager {camera_role}'
    paper = sensor_paper().model_copy(update={'abstract': abstract})
    task = ResearchTask(id='thermal', title='열화상 전조 분석', objective='열폭주 전조를 조사')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='열화상 활용', evidence_id='a0')
    candidate = candidate_input(paper, 0)
    excerpt = next(option for option in candidate['evidence_options'] if option['id'] == 'a0')
    review = grounded_review(task, candidate, decision, verdict(excerpt['text']), 'fixture')
    assert review.label is expected


def test_audit_cannot_promote_to_direct_when_the_first_assessment_disagrees():
    paper = sensor_paper()
    task = ResearchTask(id='sensor', title='센서 기반 상태 감지', objective='배터리 열폭주 감지 방법')
    decision = RelevanceDecision(candidate_id='p0', label='background', reason='background', evidence_id='a0')
    review = grounded_review(task, candidate_input(paper, 0), decision, verdict(paper.abstract), 'fixture')
    assert review.label is RelevanceLabel.UNASSESSED
    assert review.grounding_status == 'corrected'


def test_rewritten_quote_is_rejected_even_if_words_occur_in_abstract():
    paper = sensor_paper()
    task = ResearchTask(id='sensor', title='센서 기반 감지', objective='열폭주 감지')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='센서 기반 감지', evidence_id='a0')
    with pytest.raises(ValueError, match='verbatim'):
        grounded_review(task, candidate_input(paper, 0), decision,
                        verdict('The GRU model combines temperature and pressure sensor data.'), 'fixture')


def test_contiguous_abstract_quote_can_span_adjacent_blocks():
    options = {'t0': 'Thermal warning', 'a0': 'The classifier compares sensor-only',
               'a1': 'and fused observations.'}
    assert source_block(options, 'a1', 'compares sensor-only and fused') == 'a0'


@pytest.mark.parametrize(('options', 'quote'), [
    ({'a0': 'sensor data', 'a2': 'early warning'}, 'sensor data early warning'),
    ({'t0': 'thermal signal', 'a0': 'predicts failures'}, 'thermal signal predicts failures'),
    ({'a0': 'thermal signal and', 'a1': 'electrical signals predict failure'},
     'thermal signal and predict failure'),
    ({'a0': 'sensor data', 'a1': 'predicts failure. More sensor data',
      'a2': 'predicts failure again.'}, 'sensor data predicts failure'),
])
def test_noncontiguous_or_ambiguous_source_quotes_are_rejected(options, quote):
    with pytest.raises(ValueError, match='verbatim'):
        source_block(options, 'a0', quote)


def test_verbatim_quote_with_wrong_id_is_realigned_only_to_a_unique_block():
    paper = sensor_paper()
    task = ResearchTask(id='sensor', title='센서 기반 상태 감지', objective='열폭주 감지')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='센서 기반 감지', evidence_id='a0')
    candidate = candidate_input(paper, 0)
    candidate['evidence_options'] += [{'id': 'a1', 'text': 'The evaluation uses independent experiments.'}]
    review = grounded_review(task, candidate, decision, verdict(candidate['evidence_options'][-1]['text']), 'fixture')
    assert review.facts[0].evidence_id == 'a1'
    assert review.evidence == candidate['evidence_options'][-1]['text']
    candidate['evidence_options'] += [{'id': 'a2', 'text': review.evidence}]
    with pytest.raises(ValueError, match='verbatim'):
        grounded_review(task, candidate, decision, verdict(review.evidence), 'fixture')


def test_realignment_cannot_replace_an_unknown_evidence_id():
    paper = sensor_paper()
    task = ResearchTask(id='sensor', title='센서 기반 상태 감지', objective='열폭주 감지')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='센서 기반 감지', evidence_id='a0')
    audit = verdict(paper.abstract)
    audit.facts[0].evidence_id = 'a99'
    with pytest.raises(ValueError, match='Evidence ID'):
        grounded_review(task, candidate_input(paper, 0), decision, audit, 'fixture')


def test_missing_required_evidence_in_truncated_abstract_is_not_a_confirmed_negative():
    paper = sensor_paper().model_copy(update={'abstract': sensor_paper().abstract + ' More results.' * 200})
    task = ResearchTask(id='fusion', title='열화상 이미지와 센서 융합', objective='열폭주 감지')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='융합', evidence_id='a0')
    review = grounded_review(task, candidate_input(paper, 0), decision, verdict(sensor_paper().abstract), 'fixture')
    assert review.label is RelevanceLabel.UNASSESSED
    assert review.abstract_truncated


def test_abstract_availability_is_separate_from_assessment_completion():
    paper = sensor_paper()
    stats = review_statistics([paper])
    assert stats['abstract_rate'] == 1
    assert stats['assessment_rate'] == 0
    assert stats['direct_share'] == 0
    assert review_statistics([])['assessment_rate'] is None


async def test_unassessed_short_fragment_is_rechecked_with_adjacent_abstract(monkeypatch):
    import json
    from ollama import ChatResponse
    from config.settings import Settings
    from llm.relevance_grounding import verify_relevance

    task = ResearchTask(id="thermal", title="열화상 전조", objective="열화상 측정값의 비교")
    candidate = {
        "candidate_id": "p0", "title": "Thermal warning", "abstract_truncated": False,
        "evidence_options": [{"id": "t0", "text": "Thermal warning"},
                             {"id": "a0", "text": "Infrared camera readings were used for surface temperature"},
                             {"id": "a1", "text": "comparison."}],
    }
    prior = RelevanceDecision(candidate_id="p0", label="direct", reason="열화상 비교", evidence_id="a1")
    calls = []

    async def chat(_, **request):
        payload = json.loads(request["messages"][1]["content"])
        calls.append(payload)
        if len(calls) == 1:
            facts, label = [], "unassessed"
        else:
            quote = payload["candidates"][0]["evidence_options"][1]["text"]
            assert quote.endswith("temperature comparison.")
            facts = [{"kind": "method", "evidence_id": "a0", "quote": quote}]
            label = "direct"
        return ChatResponse(message={"role": "assistant", "content": json.dumps({"reviews": [
            {"candidate_id": "p0", "label": label, "reason_supported": True, "facts": facts},
        ]})})

    monkeypatch.setattr("ollama.AsyncClient.chat", chat)
    result = await verify_relevance(Settings(), "배터리 열화상", task, [candidate], {"p0": prior})
    assert result.reviews["p0"].label is RelevanceLabel.DIRECT
    assert result.reviews["p0"].facts[0].evidence_id == "a0"
    assert candidate["evidence_options"][2]["text"] == "comparison."
    assert [call["stage"] for call in result.calls] == ["grounding", "grounding_fragment_retry"]


def test_neighbor_context_also_recovers_longer_split_evidence():
    from llm.relevance_grounding import expand_evidence_fragment

    candidate = {"evidence_options": [
        {"id": "a0", "text": "The study tracks migrating birds with radar."},
        {"id": "a1", "text": "The model predicts their movement one hour ahead."},
    ]}
    expanded, key = expand_evidence_fragment(candidate, "a1")
    assert key == "a0"
    assert expanded["evidence_options"][0]["text"] == (
        "The study tracks migrating birds with radar. The model predicts their movement one hour ahead."
    )
    assert len(candidate["evidence_options"]) == 2


def test_imaging_task_comparison_does_not_require_joint_sensor_input():
    from llm.relevance_grounding import required_modalities
    task = ResearchTask(id='thermal', title='열화상 전조 신호',
                        objective='열화상에서 어떤 전조를 추출하거나 센서와 비교했는가?')
    assert required_modalities(task) == ['thermal_image']


def test_fusing_verb_supports_a_real_joint_input_method():
    abstract = 'The warning model is fusing thermal imaging and pressure sensor signals for early detection.'
    p = sensor_paper().model_copy(update={'abstract': abstract})
    task = ResearchTask(id='fusion', title='열화상과 센서 융합', objective='공동 입력 모델을 조사한다.')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='joint input', evidence_id='a0')
    result = grounded_review(task, candidate_input(p, 0), decision, verdict(abstract), 'fixture')
    assert result.label is RelevanceLabel.DIRECT


def test_predicted_temperature_is_not_evidence_of_measured_sensor_input():
    abstract = 'A temperature prediction network incorporates an LSTM and processes battery thermal images.'
    p = sensor_paper().model_copy(update={'abstract': abstract})
    task = ResearchTask(id='sensor', title='센서 신호 분석', objective='실제 센서 입력을 조사한다.')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='sensor evidence', evidence_id='a0')
    result = grounded_review(task, candidate_input(p, 0), decision, verdict(abstract), 'fixture')
    assert result.label is RelevanceLabel.BACKGROUND


def test_infrared_vision_with_thermal_precursors_is_an_imaging_input():
    abstract = 'An infrared vision method detects venting-related thermal signatures before battery thermal runaway.'
    p = sensor_paper().model_copy(update={'abstract': abstract})
    task = ResearchTask(id='thermal', title='열화상 전조 분석', objective='공간 전조를 조사한다.')
    decision = RelevanceDecision(candidate_id='p0', label='direct', reason='imaging evidence', evidence_id='a0')
    result = grounded_review(task, candidate_input(p, 0), decision, verdict(abstract), 'fixture')
    assert result.label is RelevanceLabel.DIRECT
