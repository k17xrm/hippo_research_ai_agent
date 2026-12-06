import json
from datetime import date

import pytest
from ollama import ChatResponse

from agents.search import SearchAgent, deduplicate_papers, rank_papers
from config.settings import Settings
from llm.search_relevance import OllamaRelevanceAssessor, RelevanceAssessment, with_review
from schemas.paper import Paper, PaperSource, SearchAttempt
from schemas.relevance import PaperRelevance, RelevanceLabel
from schemas.research import ResearchTask
from tools.base import PaperSearchProvider
from tools.search_availability import summarize_availability
from tools.search_constraints import SearchFilters, date_eligibility, infer_date_filters
from ui.search_results import visible_papers


def paper(identifier='one', title='Medical classifier', abstract='A transformer classifies medical images.', **kwargs):
    return Paper(source=PaperSource.ARXIV, source_id=identifier, title=title, abstract=abstract, search_query='medical classifier', **kwargs)


def task():
    return ResearchTask(id='t1', title='Compare classification', objective='Compare transformer and CNN medical image classifiers.')


def grounding_reply(kwargs):
    payload = json.loads(kwargs['messages'][1]['content'])
    proposed = {item['candidate_id']: item for item in payload['proposed_decisions']}
    return ChatResponse(message={'role':'assistant','content':json.dumps({'reviews':[
        {'candidate_id':candidate['candidate_id'], 'reason_supported':True,
         'label':proposed[candidate['candidate_id']]['label'],
         'facts':[{'kind':'support','evidence_id':'a0','quote':next(option['text'] for option in candidate['evidence_options'] if option['id']=='a0')}]}
        for candidate in payload['candidates']
    ]})})


@pytest.mark.asyncio
async def test_relevance_requires_source_evidence_and_does_not_mutate_papers(monkeypatch):
    original = [paper(), paper('two', title='Segmentation only', abstract='This method segments medical images.')]
    before = [item.model_dump_json() for item in original]
    sent = []
    async def chat(self, **kwargs):
        sent.append(kwargs)
        if 'reviews' in kwargs['format']['properties']:
            return grounding_reply(kwargs)
        return ChatResponse(message={'role':'assistant', 'content':json.dumps({'decisions':[
            {'candidate_id':'p0','label':'direct','reason':'분류 과제에 직접 해당','evidence_id':'a0'},
            {'candidate_id':'p1','label':'excluded','reason':'출력 과제가 다름','evidence_id':'a0'},
        ]})})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    assessor = OllamaRelevanceAssessor(Settings())
    result = await assessor.assess('Transformer medical classification', task(), original, SearchFilters())
    assert [item.relevance_label for item in result.papers] == [RelevanceLabel.DIRECT, RelevanceLabel.EXCLUDED]
    assert [item.model_dump_json() for item in original] == before
    for before_paper, reviewed in zip(original, result.papers, strict=True):
        assert before_paper.model_dump(exclude={'relevance'}) == reviewed.model_dump(exclude={'relevance'})
    payload = json.loads(sent[0]['messages'][1]['content'])
    assert payload['research_question'] == 'Transformer medical classification'
    assert payload['task'] == task().model_dump()
    assert result.calls[0]['request'] == sent[0]
    assert result.calls[0]['response']['message']['content']
    assert len(visible_papers(result.papers)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['invented_evidence','missing_id','duplicate_id','timeout'])
async def test_invalid_or_failed_judgment_keeps_every_candidate_unassessed(monkeypatch, failure):
    originals = [paper(), paper('two')]
    async def chat(self, **kwargs):
        if failure == 'timeout':
            raise TimeoutError('test timeout')
        decisions = [{'candidate_id':'p0','label':'direct','reason':'reason','evidence_id':'invented' if failure=='invented_evidence' else 'a0'}]
        if failure != 'missing_id':
            decisions.append({**decisions[0], 'candidate_id':'p0' if failure=='duplicate_id' else 'p1'})
        return ChatResponse(message={'role':'assistant','content':json.dumps({'decisions':decisions})})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    result = await OllamaRelevanceAssessor(Settings()).assess('medical classification', task(), originals, SearchFilters())
    assert len(result.papers) == 2
    assert all(item.relevance_label is RelevanceLabel.UNASSESSED for item in result.papers)
    assert result.errors and result.calls[0]['error_type']
    assert len(visible_papers(result.papers)) == 2


@pytest.mark.asyncio
async def test_missing_abstract_and_date_uncertainty_do_not_invent_relevance(monkeypatch):
    async def unexpected_chat(*args, **kwargs):
        raise AssertionError('These candidates should not call the model')
    monkeypatch.setattr('ollama.AsyncClient.chat', unexpected_chat)
    originals = [paper('old',year=2020),paper('boundary',year=2021),paper('missing',abstract=None,year=2024)]
    result = await OllamaRelevanceAssessor(Settings()).assess('topic',task(),originals,SearchFilters(start_date=date(2021,11,18),end_date=date(2026,11,18)))
    assert [item.relevance_label for item in result.papers] == [RelevanceLabel.EXCLUDED,RelevanceLabel.UNASSESSED,RelevanceLabel.UNASSESSED]
    assert not result.calls
    assert result.papers[0].relevance[0].method == 'constraint'


def test_direct_low_citation_paper_ranks_before_popular_background():
    direct = with_review(paper('d',citation_count=None,year=2023),PaperRelevance(task_id='t1',label='direct',reason='direct'))
    background = with_review(paper('b',citation_count=9999,year=2026),PaperRelevance(task_id='t1',label='background',reason='background'))
    excluded = with_review(paper('e',citation_count=99999,year=2026),PaperRelevance(task_id='t1',label='excluded',reason='excluded'))
    unknown = paper('u',year=2026)
    assert [item.source_id for item in rank_papers([excluded,background,unknown,direct])] == ['d','b','u','e']
    assert excluded not in visible_papers([excluded,background,unknown,direct])


def test_cross_task_dedup_retains_both_task_judgments_and_best_relevance():
    first = with_review(paper(),PaperRelevance(task_id='t1',label='excluded',reason='wrong for t1'))
    second = with_review(paper(),PaperRelevance(task_id='t2',label='direct',reason='right for t2'))
    merged = deduplicate_papers([first,second])
    assert len(merged)==1
    assert merged[0].relevance_label is RelevanceLabel.DIRECT
    assert {review.task_id for review in merged[0].relevance} == {'t1','t2'}


def test_availability_counts_empty_responses_as_success_and_separates_errors():
    rows=[SearchAttempt(source='a',query='q1',elapsed_ms=10),SearchAttempt(source='a',query='q2',elapsed_ms=20,error='HTTP 429'),SearchAttempt(source='a',query='q3',elapsed_ms=30,error='TimeoutError'),SearchAttempt(source='b',query='q',elapsed_ms=5,result_count=2)]
    result={row.source:row for row in summarize_availability(rows)}
    assert result['a'].successes==1 and result['a'].empty_responses==1
    assert result['a'].success_rate==pytest.approx(1/3)
    assert result['a'].error_counts=={'rate_limited':1,'timeout':1}
    assert result['b'].success_rate==1
    assert result['a'].model_dump()['success_rate']==pytest.approx(1/3)


@pytest.mark.asyncio
async def test_review_failure_cannot_turn_healthy_api_into_api_failure():
    class Source(PaperSearchProvider):
        name='source'
        async def search(self,query,limit):
            return [paper()]
    class BrokenReview:
        async def assess(self,*args):
            raise TimeoutError('model timeout')
    result=await SearchAgent([Source()],relevance_assessor=BrokenReview()).run(task(),queries=['medical classification'])
    assert result.status=='completed'
    assert result.availability[0].success_rate==1
    assert not result.source_failures
    assert result.relevance_errors
    assert result.papers[0].relevance_label is RelevanceLabel.UNASSESSED


@pytest.mark.asyncio
async def test_excluded_candidates_are_retained_while_api_availability_stays_100_percent():
    class Source(PaperSearchProvider):
        name='source'
        async def search(self,query,limit):
            return [paper()]
    class ExcludeReview:
        async def assess(self,query,task,papers,filters):
            return RelevanceAssessment([with_review(item,PaperRelevance(task_id=task.id,label='excluded',reason='different task')) for item in papers])
    result=await SearchAgent([Source()],relevance_assessor=ExcludeReview()).run(task(),queries=['medical classification'])
    assert result.availability[0].success_rate==1
    assert len(result.papers)==1 and visible_papers(result.papers)==[]


@pytest.mark.parametrize('text,start,end',[
    ('최근 5년 연구',date(2021,11,18),date(2026,11,18)),
    ('last 3 years',date(2023,11,18),date(2026,11,18)),
    ('2020년~2024년',date(2020,1,1),date(2024,12,31)),
    ('2020-01-03 to 2024-09-30',date(2020,1,3),date(2024,9,30)),
    ('since 2021-04-03',date(2021,4,3),None),
    ('2023년 이후',date(2023,1,1),None),
    ('until 2024',None,date(2024,12,31)),
    ('ViT architecture comparison',None,None),
])
def test_explicit_date_constraints(text,start,end):
    result=infer_date_filters(text,today=date(2026,11,18))
    assert result.start_date==start and result.end_date==end


def test_date_constraints_intersect_and_reject_conflicts():
    assert infer_date_filters('since 2020','until 2024').model_dump()=={'start_date':date(2020,1,1),'end_date':date(2024,12,31)}
    with pytest.raises(ValueError):
        infer_date_filters('since 2025','until 2024')
    result=infer_date_filters('last 1 years',today=date(2024,2,29))
    assert result.start_date==date(2023,2,28)


def test_date_eligibility_does_not_guess_a_missing_publication_day():
    filters=SearchFilters(start_date=date(2021,11,18),end_date=date(2026,11,18))
    assert date_eligibility(paper(year=2021),filters)=='unknown'
    assert date_eligibility(paper(year=2024),filters)=='in_scope'
    assert date_eligibility(paper(published_date=date(2021,12,1),year=2021),filters)=='in_scope'


@pytest.mark.asyncio
async def test_bad_evidence_id_does_not_discard_the_other_valid_decision(monkeypatch):
    async def chat(self,**kwargs):
        if 'reviews' in kwargs['format']['properties']:
            return grounding_reply(kwargs)
        return ChatResponse(message={'role':'assistant','content':json.dumps({'decisions':[
            {'candidate_id':'p0','label':'direct','reason':'valid','evidence_id':'a0'},
            {'candidate_id':'p1','label':'excluded','reason':'invalid','evidence_id':'invented'},
        ]})})
    monkeypatch.setattr('ollama.AsyncClient.chat',chat)
    result=await OllamaRelevanceAssessor(Settings()).assess('topic',task(),[paper(),paper('two')],SearchFilters())
    assert result.papers[0].relevance_label is RelevanceLabel.DIRECT
    assert result.papers[0].relevance[0].evidence=='A transformer classifies medical images.'
    assert result.papers[1].relevance_label is RelevanceLabel.UNASSESSED
    assert result.errors and result.calls[0]['error_type']=='partial_decision_validation'


def test_ui_separates_healthy_api_from_excluded_paper_and_preserves_the_record():
    from io import StringIO
    from rich.console import Console
    from core.state import ResearchState
    from ui.cli import render_search
    item=with_review(paper(),PaperRelevance(task_id='t1',label='excluded',reason='different task'))
    state=ResearchState(user_query='topic',papers=[item],search_availability=summarize_availability([SearchAttempt(source='arxiv',query='q',elapsed_ms=10,result_count=1)]))
    output=StringIO()
    render_search(Console(file=output,width=160),state)
    text=output.getvalue()
    assert '100%' in text
    assert 'Excluded from recommendations: 1' in text
    assert 'Medical classifier' not in text
    assert state.papers[0] is item


@pytest.mark.asyncio
async def test_large_pair_is_reviewed_individually_without_losing_context(monkeypatch):
    research_task = task().model_copy(update={
        'objective': task().objective + ' 임상 영상 분류의 정확도와 검증 조건을 비교한다.' * 16,
    })
    abstract = ('A transformer classifies medical images. ' * 50)[:1800]
    originals = [paper('one', abstract=abstract), paper('two', abstract=abstract)]
    assessments = []

    async def chat(self, **kwargs):
        if 'reviews' in kwargs['format']['properties']:
            return grounding_reply(kwargs)
        payload = json.loads(kwargs['messages'][1]['content'])
        assessments.append(payload)
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps({
            'decisions': [
                {'candidate_id': item['candidate_id'], 'label': 'direct',
                 'reason': '영상 분류 연구', 'evidence_id': 'a0'}
                for item in payload['candidates']
            ],
        })})

    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    result = await OllamaRelevanceAssessor(Settings()).assess(
        'Transformer medical classification', research_task, originals, SearchFilters(),
    )
    assert len(assessments) == 2
    assert all(len(payload['candidates']) == 1 for payload in assessments)
    assert all(payload['task'] == research_task.model_dump() for payload in assessments)
    for original, payload in zip(originals, assessments, strict=True):
        blocks = payload['candidates'][0]['evidence_options']
        assert ' '.join(block['text'] for block in blocks if block['id'].startswith('a')) == original.abstract.strip()
    assert [item.source_id for item in result.papers] == ['one', 'two']
    assert all(item.relevance_label is RelevanceLabel.DIRECT for item in result.papers)
    assert not result.errors

