import json
from pathlib import Path
import pytest
from agents.critic import CriticAgent, select_pages, normalize_comparison_type
from config.settings import Settings
from evaluation.critic_pilot import score
from llm.client import ChatMessage, ChatResponse
from schemas.critic import CriticCase, CriticResult, CriticDraft
from tools.paper_reader import PaperDocument


def test_selection_uses_claim_number_and_source_page():
    case = CriticCase(case_id='X', investigation_state='initial', paper_ids=['P'], claims=[
        {'claim_id': 'a', 'text': 'The warning was 23초 earlier', 'evidence_paper_ids': ['P']}])
    document = PaperDocument(sha256='abc', pages=('unrelated', '23 seconds warning'), raw_order=('unrelated', '23 seconds warning'))
    selected = select_pages(case, {'P': document})
    assert any(p['page'] == 2 for p in selected)

def test_cross_study_category_uses_model_reason_not_number():
    case = CriticCase(case_id='X', investigation_state='initial', paper_ids=['A','B'], claims=[
        {'claim_id':'a','text':'A가 B보다 더 우수하다','evidence_paper_ids':['A','B']}])
    draft = CriticDraft(verdicts=[{'claim_id':'a','error_type':'unit_mismatch','action':'reanalyze',
                                  'reason':'The metrics have different reference events and cannot be ranked.'}])
    changes = normalize_comparison_type(case, draft)
    assert draft.verdicts[0].error_type == 'invalid_cross_study_comparison'
    assert len(changes) == 1


def test_score_requires_exact_claim_and_error_type():
    gold = {'gold_status': 'provisional', 'cases': [
        {'case_id': 'X', 'errors': [{'claim_id':'a','error_type':'unit_mismatch','allowed_actions':['reanalyze']}]},
        {'case_id': 'Y', 'errors': []}]}
    results = [CriticResult(case_id='X', source_hashes={}, verdicts=[
        {'claim_id':'a','error_type':'unit_mismatch','action':'reanalyze','reason':'wrong unit'}]),
        CriticResult(case_id='Y', source_hashes={}, verdicts=[
        {'claim_id':'a','error_type':'none','action':'pass','reason':'supported'}])]
    s = score(results, gold)
    assert (s['precision'], s['recall'], s['action_accuracy']) == (1,1,1)
    results[0].verdicts[0].error_type = 'endpoint_mismatch'
    s = score(results, gold)
    assert (s['true_positives'], s['false_positives'], s['recall']) == (0,1,0)


@pytest.mark.asyncio
async def test_agent_checks_claim_coverage_and_quote(monkeypatch):
    from agents import critic
    case = CriticCase(case_id='X', investigation_state='initial', paper_ids=['P'], claims=[
        {'claim_id':'a','text':'warning 23 seconds','evidence_paper_ids':['P']}])
    monkeypatch.setattr(critic, 'read_pdf', lambda _: PaperDocument('abc', ('warning 23 seconds',), raw_order=('warning 23 seconds',)))
    async def fake_chat(settings, request):
        response = {'verdicts':[{'claim_id':'a','error_type':'none','action':'pass','reason':'supported',
                                 'evidence':[{'paper_id':'P','page':1,'quote':'warning 23 seconds'}]}]}
        return ChatResponse(ChatMessage(json.dumps(response)), {'message':{'content':json.dumps(response)}})
    monkeypatch.setattr(critic, 'chat', fake_chat)
    result = await CriticAgent(Settings()).run(case, {'P':Path('unused.pdf')})
    assert not result.warnings
    assert result.source_hashes == {'P':'abc'}
