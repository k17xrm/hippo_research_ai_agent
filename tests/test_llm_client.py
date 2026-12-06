import json

import pytest
from httpx import ReadTimeout
from ollama import ChatResponse

from config.settings import Settings
from llm.client import (
    MockLLMClient,
    OllamaLLMClient,
    _parse_research_plan_response,
    create_llm_client,
)


def test_ollama_provider_creates_ollama_client() -> None:
    client = create_llm_client(Settings(llm_provider="ollama"))
    assert isinstance(client, OllamaLLMClient)


def test_mock_mode_uses_mock_client() -> None:
    assert isinstance(create_llm_client(Settings(), mock=True), MockLLMClient)


def test_qwen_nested_plan_response_is_normalized() -> None:
    raw_response = """
    {
      "research_plan": {
        "title": "Robotics trends",
        "objective": "Analyze current robotics research trends.",
        "tasks": [
          {"id": "task-1", "title": "Scope", "objective": "Define the scope."},
          {"id": "task-2", "title": "Methods", "objectives": "Compare methods."},
          {"id": "task-3", "title": "Future work", "objective": "Identify open problems."}
        ]
      }
    }
    """

    plan = _parse_research_plan_response(raw_response, "Robotics trends")

    assert plan.original_query == "Robotics trends"
    assert plan.research_goal == "Analyze current robotics research trends."
    assert plan.tasks[1].objective == "Compare methods."


from llm.client import LLMError


@pytest.mark.asyncio
@pytest.mark.parametrize('content, expected_error', [
    ('{"invalid": true}', 'output_format_error'),
    ('', 'output_format_error'),
    (None, 'model_timeout'),
    ('http_timeout', 'model_timeout'),
])
async def test_failed_model_call_retains_request_and_available_response(monkeypatch, content, expected_error):
    async def chat(self, **kwargs):
        if content is None:
            raise TimeoutError('test timeout')
        if content == 'http_timeout':
            raise ReadTimeout('test HTTP timeout')
        return ChatResponse(model=kwargs['model'], message={'role': 'assistant', 'content': content}, eval_count=17, eval_duration=900_000_000)

    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    client = OllamaLLMClient(Settings(llm_provider='ollama'))
    with pytest.raises(LLMError) as error:
        await client.generate_plan('topic', 'prompt')
    assert error.value.error_type == expected_error
    assert client.last_call.error_type == expected_error
    assert client.last_call.request['messages'][1]['content'] == 'topic'
    if content is None or content == 'http_timeout':
        assert client.last_call.response is None
    else:
        assert client.last_call.response['message']['content'] == content
        assert client.last_call.response['eval_count'] == 17


@pytest.mark.asyncio
async def test_success_retains_the_exact_request_and_raw_server_measurements(monkeypatch):
    sent = {}
    plan = {
        'original_query': 'topic', 'research_goal': 'goal',
        'tasks': [{'id': str(index), 'title': 'title', 'objective': 'objective'} for index in range(3)],
    }

    async def chat(self, **kwargs):
        sent.update(kwargs)
        return ChatResponse(model=kwargs['model'], message={'role': 'assistant', 'content': json.dumps(plan)}, load_duration=200_000_000, eval_duration=900_000_000, prompt_eval_count=11, eval_count=22)

    monkeypatch.setattr('ollama.AsyncClient.chat', chat)
    client = OllamaLLMClient(Settings(llm_model='qwen3:8b', llm_timeout=600))
    result = await client.generate_plan('topic', 'system prompt')
    assert result.original_query == 'topic'
    assert client.last_call.request == sent
    assert client.last_call.timeout_seconds == 600
    assert client.last_call.response['load_duration'] == 200_000_000
    assert client.last_call.response['message']['content'] == json.dumps(plan)
