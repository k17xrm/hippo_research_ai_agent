import json

import pytest
from ollama import ChatResponse

from config.settings import Settings
from llm.client import LLMError, MockLLMClient
from llm.search import OllamaSearchQueryGenerator
from schemas.research import ResearchPlan
from schemas.search import MAX_QUERY_CHARACTERS, SearchQueryPlan


@pytest.mark.asyncio
async def test_query_generation_preserves_full_topic_tasks_settings_and_raw_response(monkeypatch):
    plan = ResearchPlan.model_validate(await MockLLMClient().generate_plan('해양 플라스틱 오염 조사', ''))
    sent = {}
    payload = {'subject_terms': ['ocean', 'plastic pollution'], 'tasks': [{'task_id': task.id, 'queries': ['ocean plastic pollution', 'marine microplastic monitoring']} for task in plan.tasks]}
    async def chat(self, **kwargs):
        sent.update(kwargs)
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps(payload)}, eval_count=41)
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    generator = OllamaSearchQueryGenerator(Settings())
    result = await generator.generate(plan)
    assert len(result.tasks) == len(plan.tasks)
    assert json.loads(sent['messages'][1]['content']) == plan.model_dump()
    assert generator.last_call.request == sent
    assert generator.last_call.response['eval_count'] == 41
    assert sent['options'] == {'temperature': 0, 'num_ctx': 4096, 'num_gpu': -1}
    assert f'at most {MAX_QUERY_CHARACTERS} characters' in sent['messages'][0]['content']


@pytest.mark.asyncio
async def test_query_generation_rejects_invented_task_ids(monkeypatch):
    plan = ResearchPlan.model_validate(await MockLLMClient().generate_plan('topic', ''))
    async def chat(self, **kwargs):
        return ChatResponse(message={'role': 'assistant', 'content': '{"tasks":[{"task_id":"invented","queries":["marine pollution"]}]}'})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    generator = OllamaSearchQueryGenerator(Settings())
    with pytest.raises(LLMError, match='invalid search-query plan'):
        await generator.generate(plan)
    assert generator.last_call.error_type == 'output_format_error'
    assert generator.last_call.response is not None


@pytest.mark.parametrize(
    'queries',
    [[''], ['한글 검색어'], ['ocean pollution', 'ocean  pollution'], ['a' * (MAX_QUERY_CHARACTERS + 1)]],
)
def test_search_query_schema_rejects_unusable_queries(queries):
    with pytest.raises(ValueError):
        SearchQueryPlan.model_validate({'tasks': [{'task_id': 't1', 'queries': queries}]})


@pytest.mark.asyncio
async def test_executed_queries_keep_original_topic_anchors_for_generic_tasks(monkeypatch):
    plan=ResearchPlan.model_validate(await MockLLMClient().generate_plan('의료 영상 분류의 Vision Transformer 연구',''))
    payload={'subject_terms':['vision transformer','medical image','classification'],'tasks':[{'task_id':task.id,'queries':['dataset bias','training efficiency']} for task in plan.tasks]}
    async def chat(self,**kwargs):
        return ChatResponse(message={'role':'assistant','content':json.dumps(payload)})
    monkeypatch.setattr('ollama.AsyncClient.chat',chat)
    generator=OllamaSearchQueryGenerator(Settings())
    result=await generator.generate(plan)
    assert result.subject_terms==payload['subject_terms']
    assert all(all(term in query.casefold() for term in result.subject_terms) for entry in result.tasks for query in entry.queries)
    assert json.loads(generator.last_call.response['message']['content'])==payload  # raw response retained separately


@pytest.mark.asyncio
async def test_missing_topic_anchors_is_a_query_generation_error(monkeypatch):
    plan=ResearchPlan.model_validate(await MockLLMClient().generate_plan('topic',''))
    payload={'tasks':[{'task_id':task.id,'queries':['generic methods']} for task in plan.tasks]}
    async def chat(self,**kwargs):
        return ChatResponse(message={'role':'assistant','content':json.dumps(payload)})
    monkeypatch.setattr('ollama.AsyncClient.chat',chat)
    with pytest.raises(LLMError,match='invalid search-query plan'):
        await OllamaSearchQueryGenerator(Settings()).generate(plan)


def test_query_normalization_handles_long_core_phrases_and_possessives():
    from llm.search_query_validation import parse_query_response
    payload={'subject_terms':["Parkinson's disease monitoring",'wearable sensor time series classification','research trends'],'tasks':[{'task_id':'t1','queries':['a study of recent research trends in wearable sensor time series classification for Parkinson disease monitoring']}]}
    result=parse_query_response(json.dumps(payload),{'t1'})
    assert result.subject_terms==['Parkinson disease monitoring','wearable sensor time series classification']
    assert 'research trends' not in result.tasks[0].queries[0]
    assert all(term.casefold() in result.tasks[0].queries[0].casefold() for term in result.subject_terms)


def test_adding_missing_subject_terms_does_not_fail_only_because_word_count_exceeds_16():
    from llm.search_query_validation import parse_query_response
    payload={'subject_terms':['a b c d e','f g h i j','k l m n o'],'tasks':[{'task_id':'t1','queries':['p q r s']}]}
    result=parse_query_response(json.dumps(payload),{'t1'})
    assert len(result.tasks[0].queries[0].split())>16
    assert len(result.tasks[0].queries[0]) < MAX_QUERY_CHARACTERS


@pytest.mark.parametrize(
    ('subject_terms', 'queries', 'invalid_field'),
    [
        (['Vision Transformer', '의료 영상 분류'], ['clinical validation'], 'subject_terms'),
        (['Vision Transformer'], ['ViT 의료 영상 분류', 'ViT 의료 영상 오류 분석'], 'task queries'),
    ],
)
def test_query_normalization_requests_translation_before_discarding_non_latin_concepts(
    subject_terms, queries, invalid_field,
):
    from llm.search_query_validation import parse_query_response

    payload = {'subject_terms': subject_terms, 'tasks': [{'task_id': 't1', 'queries': queries}]}
    with pytest.raises(ValueError, match=f'Translate {invalid_field} into English'):
        parse_query_response(json.dumps(payload), {'t1'})


def test_overlapping_subject_terms_fit_without_losing_query_keywords():
    from llm.search_query_validation import parse_query_response

    anchors = [
        'medical image classification vision transformer',
        'medical image classification deep learning models',
        'medical image classification technology trends',
    ]
    query = 'Vision Transformer clinical validation classification external datasets medical image'
    payload = {'subject_terms': anchors, 'tasks': [{'task_id': 't1', 'queries': [query, query.lower()]}]}
    assert len(' '.join([*anchors, query])) > MAX_QUERY_CHARACTERS

    result = parse_query_response(json.dumps(payload), {'t1'})
    [final_query] = result.tasks[0].queries
    assert len(final_query) <= MAX_QUERY_CHARACTERS
    assert set(' '.join([*anchors, query]).casefold().split()) <= set(final_query.casefold().split())


@pytest.mark.asyncio
async def test_invalid_query_response_gets_one_bounded_format_correction(monkeypatch):
    plan=ResearchPlan.model_validate(await MockLLMClient().generate_plan('Ocean plastic pollution',''))
    responses=iter([{'subject_terms':['ocean'],'tasks':[{'task_id':'wrong','queries':['ocean pollution']}]},{'subject_terms':['ocean'],'tasks':[{'task_id':task.id,'queries':['plastic pollution']} for task in plan.tasks]}])
    requests=[]
    async def chat(self,**kwargs):
        requests.append(kwargs)
        return ChatResponse(message={'role':'assistant','content':json.dumps(next(responses))})
    monkeypatch.setattr('ollama.AsyncClient.chat',chat)
    generator=OllamaSearchQueryGenerator(Settings())
    result=await generator.generate(plan)
    assert len(requests)==2 and len(generator.call_history)==2
    assert generator.call_history[0].error_type=='output_format_error'
    assert generator.last_call.error_type is None
    assert 'FORMAT CORRECTION' in requests[1]['messages'][0]['content']
    assert {task.task_id for task in result.tasks}=={task.id for task in plan.tasks}


@pytest.mark.asyncio
async def test_final_query_error_reports_the_validation_condition_without_raw_input(monkeypatch):
    plan=ResearchPlan.model_validate(await MockLLMClient().generate_plan('private original query',''))
    requests=[]
    async def chat(self,**kwargs):
        requests.append(kwargs)
        return ChatResponse(message={'role':'assistant','content':'{"subject_terms":["ocean"],"tasks":[{"task_id":"wrong","queries":["ocean"]}]}'})
    monkeypatch.setattr('ollama.AsyncClient.chat',chat)
    with pytest.raises(LLMError,match='task IDs must match') as error:
        await OllamaSearchQueryGenerator(Settings()).generate(plan)
    assert len(requests)==2
    assert 'private original query' not in str(error.value)


def test_query_schema_exposes_runtime_character_budget_to_model():
    from schemas.search import TaskSearchQueries
    schema = TaskSearchQueries.model_json_schema()
    assert schema['properties']['queries']['items']['maxLength'] == MAX_QUERY_CHARACTERS == 200
    assert schema['properties']['queries']['items']['minLength'] == 1
    at_limit = 'a' * MAX_QUERY_CHARACTERS
    assert TaskSearchQueries(task_id='t1', queries=[at_limit]).queries == [at_limit]
    # Harmless whitespace must be normalized before applying the length budget.
    assert TaskSearchQueries(task_id='t1', queries=['ocean' + ' ' * 200 + 'pollution']).queries == ['ocean pollution']


@pytest.mark.asyncio
async def test_overlength_query_correction_uses_failed_response_and_keeps_topic(monkeypatch):
    from llm.search_query_validation import parse_query_response
    plan = ResearchPlan.model_validate(await MockLLMClient().generate_plan('Battery thermal runaway early warning', ''))
    anchors = ['battery thermal runaway', 'early warning prediction']
    # The raw query fits, but the added subject keywords make it too long.
    raw_query = (
        'thermal imaging sensor fusion temperature voltage temporal features preprocessing '
        'evaluation validation robustness uncertainty calibration cross dataset transfer uncertainty'
    )
    assert len(raw_query) < MAX_QUERY_CHARACTERS
    failed = {'subject_terms': anchors, 'tasks': [{'task_id': task.id, 'queries': [raw_query]} for task in plan.tasks]}
    with pytest.raises(ValueError):
        parse_query_response(json.dumps(failed), {task.id for task in plan.tasks})
    fixed = {'subject_terms': anchors, 'tasks': [{'task_id': task.id, 'queries': ['thermal imaging sensor fusion']} for task in plan.tasks]}
    requests = []
    async def chat(self, **kwargs):
        requests.append(kwargs)
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps(failed if len(requests) == 1 else fixed)})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    generator = OllamaSearchQueryGenerator(Settings())
    result = await generator.generate(plan)
    assert len(requests) == 2
    previous = next(message for message in requests[1]['messages'] if message['role'] == 'assistant')
    assert json.loads(previous['content']) == failed
    assert f'at most {MAX_QUERY_CHARACTERS} characters' in requests[1]['messages'][-1]['content']
    assert result.subject_terms == anchors
    assert {task.task_id for task in result.tasks} == {task.id for task in plan.tasks}
    for task in result.tasks:
        assert all(len(query) <= MAX_QUERY_CHARACTERS and all(term in query for term in anchors) for query in task.queries)
    assert json.loads(generator.call_history[0].response['message']['content']) == failed
    assert generator.call_history[0].error_type == 'output_format_error'


@pytest.mark.asyncio
async def test_failed_length_correction_stops_after_two_calls_without_truncating(monkeypatch):
    plan = ResearchPlan.model_validate(await MockLLMClient().generate_plan('private original query', ''))
    failed = {'subject_terms': ['battery thermal runaway'], 'tasks': [{'task_id': task.id, 'queries': ['temperature ' * 20]} for task in plan.tasks]}
    requests = []
    async def chat(self, **kwargs):
        requests.append(kwargs)
        return ChatResponse(message={'role': 'assistant', 'content': json.dumps(failed)})
    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    generator = OllamaSearchQueryGenerator(Settings())
    with pytest.raises(LLMError) as error:
        await generator.generate(plan)
    assert error.value.error_type == 'output_format_error'
    assert len(requests) == len(generator.call_history) == 2
    assert f'at most {MAX_QUERY_CHARACTERS} characters' in str(error.value)
    assert 'private original query' not in str(error.value)
    assert all(json.loads(call.response['message']['content']) == failed for call in generator.call_history)
