import asyncio
import json
from types import SimpleNamespace

import pytest

from config.settings import Settings
from llm.client import LLMError, MockLLMClient, OllamaLLMClient, chat
from schemas.research import ResearchPlan

PLAN = asyncio.run(MockLLMClient().generate_plan("q", ""))


class FakeMessage:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)]
        self.stop_reason = stop_reason
        self.usage = SimpleNamespace(input_tokens=11, output_tokens=7)

    def model_dump(self, mode="json"):
        return {"stop_reason": self.stop_reason, "usage": {"input_tokens": 11, "output_tokens": 7}}


def install_fake(monkeypatch, message):
    captured = {}

    async def create(**params):
        captured.update(params)
        return message

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client_kwargs"] = kwargs
            self.messages = SimpleNamespace(create=create)
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))

    monkeypatch.setattr("anthropic.AsyncAnthropic", FakeClient)
    return captured


def settings(**kw):
    return Settings(llm_provider="anthropic", llm_model="claude-opus-5-5", anthropic_api_key="k", **kw)


async def test_generate_plan_through_claude(monkeypatch):
    captured = install_fake(monkeypatch, FakeMessage(json.dumps(PLAN)))
    client = OllamaLLMClient(settings())
    plan = await client.generate_plan("q", "SYSTEM")

    assert isinstance(plan, ResearchPlan)
    assert captured["system"] == "SYSTEM"
    assert captured["messages"] == [{"role": "user", "content": "q"}]
    assert captured["output_config"]["format"]["type"] == "json_schema"
    assert captured["output_config"]["effort"] == "low"
    assert captured["fallbacks"] == "default"
    assert client.last_call.host == "https://api.anthropic.com"
    assert client.last_call.response["eval_count"] == 7
    assert json.loads(client.last_call.response["message"]["content"]) == PLAN


async def test_think_and_num_predict_are_mapped(monkeypatch):
    captured = install_fake(monkeypatch, FakeMessage("{}"))
    request = {"model": "claude-opus-5-5", "messages": [{"role": "user", "content": "x"}],
               "options": {"num_predict": 6000}, "think": True}
    response = await chat(settings(), request)
    assert response.message.content == "{}"
    assert captured["max_tokens"] == 6000
    assert captured["output_config"] == {"effort": "medium"}


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
async def test_incomplete_claude_output_is_a_format_error(monkeypatch, stop_reason):
    install_fake(monkeypatch, FakeMessage("{", stop_reason))
    with pytest.raises(LLMError) as exc:
        await OllamaLLMClient(settings()).generate_plan("q", "S")
    assert exc.value.error_type == "output_format_error"


async def test_unknown_provider_is_rejected():
    with pytest.raises(LLMError):
        await chat(Settings(llm_provider="nope"), {"model": "m", "messages": []})
