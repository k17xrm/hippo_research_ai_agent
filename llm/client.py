"""Provider-independent interface and Ollama/Anthropic/Mock implementations."""

import asyncio
import json
from abc import ABC, abstractmethod
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from httpx import TimeoutException
from pydantic import ValidationError

from config.settings import Settings
from schemas.research import ResearchPlan


class LLMError(RuntimeError):
    """An actionable, user-facing LLM failure."""

    def __init__(self, message: str, *, error_type: str = "model_call_failure") -> None:
        super().__init__(message)
        self.error_type = error_type


@dataclass
class LLMCallRecord:
    """The exact explicit request and SDK response of one model call."""

    provider: str
    host: str
    timeout_seconds: float
    request: dict[str, Any]
    response: dict[str, Any] | None = None
    error_type: str | None = None


class LLMClient(ABC):
    @abstractmethod
    async def generate_plan(self, query: str, system_prompt: str) -> Any:
        """Return data that can be validated as a ResearchPlan."""


SUPPORTED_PROVIDERS = ("ollama", "anthropic")

# Models that accept server-side refusal fallbacks (beta server-side-fallback-2026-07-01).
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


@dataclass
class ChatMessage:
    content: str
    role: str = "assistant"


@dataclass
class ChatResponse:
    """Ollama-shaped response so every caller can read ``.message.content``."""

    message: ChatMessage
    raw: dict[str, Any]

    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        del mode
        return deepcopy(self.raw)


async def _anthropic_chat(settings: Settings, request: dict[str, Any]) -> ChatResponse:
    """Translate an Ollama-style chat request into a Claude Messages API call."""
    import anthropic

    system = "\n\n".join(m["content"] for m in request["messages"] if m["role"] == "system")
    messages = [
        {"role": m["role"], "content": m["content"]}
        for m in request["messages"]
        if m["role"] != "system"
    ]
    options = request.get("options") or {}
    params: dict[str, Any] = {
        "model": request["model"],
        "max_tokens": int(options.get("num_predict") or 16000),
        "messages": messages,
        # Claude always thinks; map Ollama's think flag to effort instead.
        "output_config": {"effort": "medium" if request.get("think") else "low"},
    }
    if system:
        params["system"] = system
    if request.get("format"):
        # transform_schema moves unsupported constraints (minLength, maxItems, ...) into
        # descriptions; callers still validate the full schema with Pydantic afterwards.
        params["output_config"]["format"] = {
            "type": "json_schema",
            "schema": anthropic.transform_schema(request["format"]),
        }

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, timeout=settings.llm_timeout)
    if request["model"] in _FALLBACK_MODELS:
        response = await client.beta.messages.create(
            **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
        )
    else:
        response = await client.messages.create(**params)

    text = "".join(block.text for block in response.content if block.type == "text")
    raw = response.model_dump(mode="json")
    raw["message"] = {"role": "assistant", "content": text}
    raw["prompt_eval_count"] = response.usage.input_tokens
    raw["eval_count"] = response.usage.output_tokens
    if response.stop_reason == "refusal":
        raise ValueError("Claude declined the request (stop_reason=refusal).")
    if response.stop_reason == "max_tokens":
        raise ValueError("Claude hit max_tokens before finishing the JSON response.")
    return ChatResponse(ChatMessage(text), raw)


async def chat(settings: Settings, request: dict[str, Any]) -> Any:
    """Send one Ollama-style chat request to the configured provider.

    The result exposes ``.message.content`` and ``.model_dump(mode="json")`` for both providers.
    """
    if settings.llm_provider == "ollama":
        from ollama import AsyncClient

        client = AsyncClient(host=settings.ollama_host, timeout=settings.llm_timeout)
        return await client.chat(**request)
    if settings.llm_provider == "anthropic":
        return await _anthropic_chat(settings, request)
    raise LLMError(f"Unsupported LLM provider: {settings.llm_provider}")


def _parse_research_plan_response(raw_plan: str, query: str) -> ResearchPlan:
    """Accept the direct schema and Qwen's nested research-plan variant."""
    payload = json.loads(raw_plan)
    if not isinstance(payload, dict):
        raise ValueError("The Ollama response must be a JSON object.")

    nested_plan = payload.get("research_plan")
    if isinstance(nested_plan, dict):
        normalized_tasks = []
        for task in nested_plan.get("tasks", []):
            if not isinstance(task, dict):
                normalized_tasks.append(task)
                continue
            normalized_task = dict(task)
            if "objective" not in normalized_task and "objectives" in normalized_task:
                normalized_task["objective"] = normalized_task["objectives"]
            normalized_tasks.append(normalized_task)

        payload = {
            "original_query": query,
            "research_goal": (
                nested_plan.get("research_goal")
                or nested_plan.get("objective")
                or nested_plan.get("title")
            ),
            "tasks": normalized_tasks,
        }

    return ResearchPlan.model_validate(payload)


class MockLLMClient(LLMClient):
    async def generate_plan(self, query: str, system_prompt: str) -> dict[str, Any]:
        del system_prompt
        await asyncio.sleep(0)  # yield control without inventing a fake delay
        korean = any("가" <= char <= "힣" for char in query)
        if korean:
            goal = f"'{query}'에 관한 체계적인 문헌 조사를 위한 범위와 관점을 정의한다."
            tasks = [
                ("개념 및 범위 정립", "핵심 개념, 용어, 연구 범위와 평가 기준을 정의한다."),
                ("주요 접근법과 발전 과정", "대표적인 접근법과 시간에 따른 연구 방향의 변화를 조사한다."),
                ("방법론 및 평가 비교", "사용되는 방법론, 데이터, 실험 설계와 평가 지표를 비교한다."),
                ("한계와 향후 연구", "현재 연구의 한계, 미해결 문제와 유망한 후속 연구를 파악한다."),
            ]
        else:
            goal = f"Define a systematic literature-review scope and perspectives for: {query}"
            tasks = [
                ("Concepts and scope", "Define key concepts, terminology, scope, and evaluation criteria."),
                ("Major approaches and evolution", "Investigate major approaches and how the field has evolved."),
                ("Methods and evaluation", "Compare methods, datasets, experimental designs, and metrics."),
                ("Limitations and future work", "Identify limitations, open problems, and promising directions."),
            ]
        return {
            "original_query": query,
            "research_goal": goal,
            "tasks": [
                {"id": f"task-{index}", "title": title, "objective": objective}
                for index, (title, objective) in enumerate(tasks, start=1)
            ],
        }


class OllamaLLMClient(LLMClient):
    def __init__(self, settings: Settings) -> None:
        if settings.llm_provider not in SUPPORTED_PROVIDERS:
            raise LLMError(f"Unsupported LLM provider: {settings.llm_provider}")
        self.settings = settings
        self.last_call: LLMCallRecord | None = None

    async def generate_plan(self, query: str, system_prompt: str) -> ResearchPlan:
        request = {
            "model": self.settings.llm_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": query},
            ],
            "format": ResearchPlan.model_json_schema(),
            "options": {"temperature": 0, "num_ctx": 4096, "num_gpu": -1},
            "think": False,
            "stream": False,
        }
        self.last_call = LLMCallRecord(
            provider=self.settings.llm_provider,
            host=self.settings.llm_host,
            timeout_seconds=self.settings.llm_timeout,
            request=deepcopy(request),
        )
        try:
            async with asyncio.timeout(self.settings.llm_timeout):
                response = await chat(self.settings, request)
            # Capture before validation so malformed output keeps its raw text and usage.
            self.last_call.response = response.model_dump(mode="json")
            if not response.message.content:
                raise LLMError("The LLM returned no valid research plan.", error_type="output_format_error")
            return _parse_research_plan_response(response.message.content, query)
        except LLMError as exc:
            self.last_call.error_type = exc.error_type
            raise
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError) as exc:
            self.last_call.error_type = "output_format_error"
            raise LLMError("The LLM returned an invalid research plan.", error_type="output_format_error") from exc
        except (TimeoutError, TimeoutException) as exc:
            self.last_call.error_type = "model_timeout"
            raise LLMError(
                f"The LLM request timed out after {self.settings.llm_timeout:g} seconds.",
                error_type="model_timeout",
            ) from exc
        except Exception as exc:
            self.last_call.error_type = "model_call_failure"
            raise LLMError(f"LLM request failed: {exc}") from exc


def create_llm_client(settings: Settings, mock: bool = False) -> LLMClient:
    return MockLLMClient() if mock else OllamaLLMClient(settings)
