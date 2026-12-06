"""Task-specific model judgments, separate from source availability."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RelevanceLabel(str, Enum):
    DIRECT = "direct"
    BACKGROUND = "background"
    EXCLUDED = "excluded"
    UNASSESSED = "unassessed"


class GroundedFact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["input", "target", "method", "support"]
    evidence_id: str = Field(min_length=1, max_length=10)
    quote: str = Field(min_length=1, max_length=240)


class PaperRelevance(BaseModel):
    task_id: str
    label: RelevanceLabel = RelevanceLabel.UNASSESSED
    reason: str
    evidence: str = ""
    method: Literal["model", "constraint", "unassessed"] = "unassessed"
    model_id: str | None = None
    abstract_truncated: bool = False
    facts: list[GroundedFact] = Field(default_factory=list)
    grounding_status: Literal["unverified", "verified", "corrected"] = "unverified"


class RelevanceDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    candidate_id: str
    label: RelevanceLabel
    reason: str = Field(min_length=1, max_length=300)
    evidence_id: str = Field(default="", max_length=10)


class RelevanceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decisions: list[RelevanceDecision] = Field(min_length=1, max_length=2)


class GroundingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    candidate_id: str
    reason_supported: bool
    label: RelevanceLabel
    facts: list[GroundedFact] = Field(max_length=4)


class GroundingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviews: list[GroundingDecision] = Field(min_length=1, max_length=2)
