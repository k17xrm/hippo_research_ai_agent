"""Structured findings and source locations from a supplied full-text PDF."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


FindingKind = Literal["method", "data", "evaluation", "result", "limitation"]
FINDING_KINDS: tuple[FindingKind, ...] = ("method", "data", "evaluation", "result", "limitation")


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    page: int = Field(ge=1)
    quote: str = Field(min_length=8, max_length=480)
    locator: str | None = None


class Measurement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    value: str = Field(min_length=1)
    unit: str | None = None
    conditions: list[str]
    comparator: str | None = None


class FindingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: FindingKind
    claim: str = Field(min_length=1)
    measurement: Measurement | None = None
    evidence: list[Evidence] = Field(min_length=1)


class AnalysisDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    findings: list[FindingDraft]


class Finding(FindingDraft):
    id: str
    status: Literal["evidence_matched", "unverified"]
    warnings: list[str] = Field(default_factory=list)


class PaperAnalysis(BaseModel):
    paper_id: str
    task_ids: list[str] = Field(default_factory=list)
    path: str
    source_url: str | None = None
    sha256: str | None = None
    page_count: int | None = None
    pages_read: list[int] = Field(default_factory=list)
    status: Literal["complete", "partial", "unavailable"]
    findings: list[Finding] = Field(default_factory=list)
    unverified_kinds: list[FindingKind] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    calls: list[dict] = Field(default_factory=list)
    source_reconciliation: list[dict] = Field(default_factory=list)
