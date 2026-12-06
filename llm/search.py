"""Bounded Ollama query generation with auditable format correction."""

import asyncio
import json
from copy import deepcopy
from pathlib import Path
from typing import Protocol

from httpx import TimeoutException
from pydantic import ValidationError

from config.settings import Settings
from llm.client import SUPPORTED_PROVIDERS, LLMCallRecord, LLMError, chat
from llm.search_query_validation import parse_query_response, validation_detail
from schemas.research import ResearchPlan
from schemas.search import MAX_QUERY_CHARACTERS, SearchQueryPlan


class SearchQueryGenerator(Protocol):
    async def generate(self, plan: ResearchPlan) -> SearchQueryPlan: ...


class OllamaSearchQueryGenerator:
    def __init__(self, settings: Settings) -> None:
        if settings.llm_provider not in SUPPORTED_PROVIDERS:
            raise LLMError(f'Unsupported LLM provider: {settings.llm_provider}')
        self.settings = settings
        self.last_call: LLMCallRecord | None = None
        self.call_history: list[LLMCallRecord] = []

    async def generate(self, plan: ResearchPlan) -> SearchQueryPlan:
        prompt = (Path(__file__).resolve().parents[1] / 'prompts' / 'search.md').read_text(encoding='utf-8')
        prompt = prompt.replace('{max_query_characters}', str(MAX_QUERY_CHARACTERS))
        schema = SearchQueryPlan.model_json_schema()
        schema['required'] = ['tasks', 'subject_terms']
        schema['properties']['subject_terms']['minItems'] = 1
        self.call_history = []
        correction = ''
        failed_content = None
        for attempt in range(2):
            messages = [
                {'role': 'system', 'content': prompt + correction},
                {'role': 'user', 'content': json.dumps(plan.model_dump(), ensure_ascii=False)},
            ]
            if failed_content is not None:
                messages.extend([
                    {'role': 'assistant', 'content': failed_content},
                    {'role': 'user', 'content': (
                        'Repair the preceding response for the SAME original research plan. '
                        'Translate every subject phrase and query into English and keep '
                        'the distinguishing concepts for each task after the shared subject terms. '
                        'Rewrite subject_terms as short, non-overlapping core phrases, '
                        'ideally 1-3 words each, instead of restating the full research question. '
                        f'Each final query must be at most {MAX_QUERY_CHARACTERS} characters '
                        'INCLUDING all subject_terms. Shorten redundant wording; keep the '
                        'topic, essential restrictions, every original task ID and its facet. '
                        'The validator adds omitted subject phrases before checking length. '
                        'Use shorter meaningful subject phrases if necessary; never cut off '
                        'a query or drop its constraints to fit. Return only the requested JSON.'
                    )},
                ])
            request = {
                'model': self.settings.llm_model,
                'messages': messages,
                'format': schema,
                'options': {'temperature': 0, 'num_ctx': 4096, 'num_gpu': -1},
                'think': False, 'stream': False,
            }
            call = LLMCallRecord(self.settings.llm_provider, self.settings.llm_host, self.settings.llm_timeout, deepcopy(request))
            self.last_call = call
            self.call_history.append(call)
            try:
                async with asyncio.timeout(self.settings.llm_timeout):
                    response = await chat(self.settings, request)
                call.response = response.model_dump(mode='json')
                return parse_query_response(response.message.content, {task.id for task in plan.tasks})
            except (TimeoutError, TimeoutException) as exc:
                call.error_type = 'model_timeout'
                raise LLMError('Search-query generation timed out.', error_type='model_timeout') from exc
            except (ValidationError, ValueError, TypeError) as exc:
                call.error_type = 'output_format_error'
                detail = validation_detail(exc)
                if attempt == 0:
                    if call.response is not None:
                        failed_content = call.response['message']['content']
                    correction = '\nFORMAT CORRECTION: Previous response failed validation: ' + detail + '\nReturn only the requested schema. Copy all original task IDs exactly, use 1-3 meaningful short English subject phrases, and use short keyword queries.'
                    continue
                raise LLMError(f'The LLM returned an invalid search-query plan. {detail}', error_type='output_format_error') from exc
            except Exception as exc:
                call.error_type = 'model_call_failure'
                raise LLMError(f'Search-query generation failed: {exc}') from exc
        raise AssertionError('Query generation exhausted its bounded attempts.')
