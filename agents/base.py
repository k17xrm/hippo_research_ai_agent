"""Minimal common interface for present and future agents."""
# 한국어: 현재와 미래의 모든 에이전트가 따르는 최소 공통 인터페이스.

import inspect
from abc import ABC, abstractmethod
from typing import Any

from core.events import AgentEvent, AgentStatus, EventHandler


# 모든 에이전트의 추상 기반 클래스. 이름(name)과 이벤트 핸들러를 공유한다.
class BaseAgent(ABC):
    name: str

    def __init__(self, event_handler: EventHandler | None = None) -> None:
        self.event_handler = event_handler

    # 상태 이벤트를 UI로 방출한다. 핸들러가 동기/비동기 어느 쪽이든 안전하게 처리한다.
    async def emit(self, status: AgentStatus, message: str) -> None:
        if self.event_handler is None:
            return
        result = self.event_handler(
            AgentEvent(agent=self.name, status=status, message=message)
        )
        if inspect.isawaitable(result):
            await result

    # 에이전트별 핵심 실행 로직은 하위 클래스에서 구현한다.
    @abstractmethod
    async def run(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError
