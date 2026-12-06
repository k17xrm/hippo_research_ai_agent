"""Pydantic models for Planner evaluation inputs, reviews, and run records."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class Difficulty(str, Enum):
    SIMPLE = "simple"
    MEDIUM = "medium"
    COMPLEX = "complex"


class GoldStatus(str, Enum):
    PROVISIONAL = "provisional"
    APPROVED = "approved"


class Verdict(str, Enum):
    MATCHED = "matched"
    MISSED = "missed"
    DUPLICATE = "duplicate"
    DISTINCT = "distinct"
    NOT_ASSESSED = "not_assessed"


class CriterionVerdict(str, Enum):
    """A human verdict for one Search-Agent handoff criterion."""

    PASS = "pass"
    FAIL = "fail"
    NOT_ASSESSED = "not_assessed"


class ResearchDomain(BaseModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str = ""


class GoldCase(BaseModel):
    case_id: str
    research_topic: str
    difficulty: Difficulty
    required_research_domains: list[ResearchDomain] = Field(min_length=1)
    optional_research_domains: list[ResearchDomain] = Field(default_factory=list)
    expected_research_questions: list[str] = Field(default_factory=list)
    evaluation_notes: str
    gold_status: GoldStatus = GoldStatus.PROVISIONAL
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None


class DomainReview(BaseModel):
    case_id: str
    run_id: str
    domain_id: str
    verdict: Verdict
    task_ids: list[str] = Field(default_factory=list)
    evidence: str = ""
    reviewer: str
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PairReview(BaseModel):
    case_id: str
    run_id: str
    task_id_a: str
    task_id_b: str
    verdict: Verdict
    evidence: str = ""
    reviewer: str
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TaskReview(BaseModel):
    """Human review overlay for the five Task Validity criteria."""

    case_id: str
    run_id: str
    task_id: str
    related_to_topic: CriterionVerdict
    research_question_defined: CriterionVerdict
    searchable: CriterionVerdict
    keywords_or_scope_definable: CriterionVerdict
    expected_output_and_done_condition: CriterionVerdict
    evidence: str = ""
    reviewer: str
    reviewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PlannerRun(BaseModel):
    """One immutable execution record. Unknown measurements remain null, never fabricated."""

    run_id: str = Field(default_factory=lambda: str(uuid4()))
    record_version: int = 1
    case_id: str
    research_topic: str | None = None
    difficulty: Difficulty | None = None
    repeat_index: int
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    success: bool
    plan: dict[str, Any] | None = None
    error_type: str | None = None
    error_message: str | None = None
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    retry_count: int | None = None
    task_count: int | None = None
    model_provider: str
    model_id: str
    model_host: str | None = None
    timeout_seconds: float | None = None
    temperature: float | None = None
    request_parameters: dict[str, Any] | None = None
    raw_response: dict[str, Any] | None = None
    model_total_duration_ms: float | None = None
    load_duration_ms: float | None = None
    prompt_eval_duration_ms: float | None = None
    generation_duration_ms: float | None = None
    prompt_sha256: str
    prompt_path: str

