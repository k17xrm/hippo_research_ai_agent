"""State for a single research session."""

from uuid import uuid4
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.events import AgentStatus
from schemas.research import ResearchPlan
from schemas.paper import Paper, SearchResult
from schemas.search import SearchQueryPlan
from schemas.analysis import PaperAnalysis
from schemas.critic import CriticResult
from tools.search_availability import SourceAvailability


class AnalysisSourceStatus(BaseModel):
    paper_id: str
    title: str
    status: Literal["downloaded", "unavailable"]
    detail: str
    url: str | None = None


class ResearchState(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid4()))
    user_query: str
    research_plan: ResearchPlan | None = None
    search_performed: bool = False
    search_query_plan: SearchQueryPlan | None = None
    search_query_call: dict[str, Any] | None = None
    search_results: list[SearchResult] = Field(default_factory=list)
    papers: list[Paper] = Field(default_factory=list)
    search_availability: list[SourceAvailability] = Field(default_factory=list)
    relevance_warnings: list[str] = Field(default_factory=list)
    analysis_sources: list[AnalysisSourceStatus] = Field(default_factory=list)
    analysis_results: list[PaperAnalysis] = Field(default_factory=list)
    critic_results: list[CriticResult] = Field(default_factory=list)
    critic_warnings: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    current_status: AgentStatus = AgentStatus.WAITING
    error_message: str | None = None
