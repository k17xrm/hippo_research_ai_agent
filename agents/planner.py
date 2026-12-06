"""Planner agent: research decomposition only, no paper retrieval."""
# 한국어: 연구 주제를 조사 과제로 분해하는 계획 전용 에이전트. 논문 검색은 수행하지 않는다.

from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agents.base import BaseAgent
from core.events import AgentStatus, EventHandler
from core.state import ResearchState
from llm.client import LLMClient, LLMError
from schemas.research import ResearchPlan


# 계획 생성 실패를 나타내는 전용 예외.
class PlannerError(RuntimeError):
    pass


class PlannerAgent(BaseAgent):
    name = "planner"

    def __init__(
        self,
        llm_client: LLMClient,
        event_handler: EventHandler | None = None,
        prompt_path: Path | None = None,
    ) -> None:
        super().__init__(event_handler)
        self.llm_client = llm_client
        # 프롬프트는 코드와 분리된 prompts/planner.md에서 읽는다.
        self.prompt_path = prompt_path or (
            Path(__file__).resolve().parents[1] / "prompts" / "planner.md"
        )

    async def run(self, query: str, state: ResearchState) -> ResearchPlan:
        # 빈 주제는 즉시 거부한다.
        query = query.strip()
        if not query:
            await self._fail(state, "Research topic must not be empty.")
            raise PlannerError("Research topic must not be empty.")

        try:
            # THINKING → WORKING 상태를 이벤트로 알리며 LLM에 계획 생성을 요청한다.
            state.current_status = AgentStatus.THINKING
            await self.emit(AgentStatus.THINKING, "Understanding research topic...")
            prompt = self.prompt_path.read_text(encoding="utf-8")

            state.current_status = AgentStatus.WORKING
            await self.emit(AgentStatus.WORKING, "Requesting LLM research plan...")
            raw_plan: Any = await self.llm_client.generate_plan(query, prompt)
            await self.emit(AgentStatus.WORKING, "LLM response received.")
            await self.emit(AgentStatus.WORKING, "Validating ResearchPlan...")

            # LLM 응답 형태(객체/JSON 문자열/딕셔너리)에 맞춰 ResearchPlan으로 검증한다.
            plan = (
                raw_plan
                if isinstance(raw_plan, ResearchPlan)
                else ResearchPlan.model_validate_json(raw_plan)
                if isinstance(raw_plan, (str, bytes, bytearray))
                else ResearchPlan.model_validate(raw_plan)
            )
            # 검증된 계획을 세션 상태에 저장하고 완료 이벤트를 방출한다.
            state.research_plan = plan
            state.current_status = AgentStatus.COMPLETED
            state.error_message = None
            await self.emit(AgentStatus.WORKING, "ResearchPlan validated.")
            await self.emit(AgentStatus.COMPLETED, "Planner completed.")
            return plan
        # 스키마 위반 등 잘못된 계획은 PlannerError로 변환해 알린다.
        except (ValidationError, ValueError, TypeError) as exc:
            await self._fail(state, "The LLM returned an invalid research plan.")
            raise PlannerError("The LLM returned an invalid research plan.") from exc
        # LLM 호출·파일 읽기 실패도 동일하게 처리한다.
        except (LLMError, OSError) as exc:
            await self._fail(state, str(exc))
            raise PlannerError(str(exc)) from exc

    # 실패 시 상태와 오류 메시지를 남기고 ERROR 이벤트를 방출한다.
    async def _fail(self, state: ResearchState, message: str) -> None:
        state.current_status = AgentStatus.ERROR
        state.error_message = message
        await self.emit(AgentStatus.ERROR, message)
