"""Normalized paper candidates and auditable source/query histories."""

import re
from datetime import date, datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator
from schemas.relevance import PaperRelevance, RelevanceLabel
from schemas.abstract import AbstractAttempt, AbstractRecord
from tools.search_constraints import SearchFilters
from tools.search_availability import SourceAvailability


class PaperSource(str, Enum):
    SEMANTIC_SCHOLAR = "semantic_scholar"
    ARXIV = "arxiv"
    OPENALEX = "openalex"
    CROSSREF = "crossref"
    IEEE = "ieee"


class PaperProvenance(BaseModel):
    source: PaperSource
    source_id: str = Field(min_length=1)
    url: HttpUrl | None = None
    search_query: str = Field(min_length=1)


class Paper(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source: PaperSource
    source_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    abstract: str | None = None
    abstract_records: list[AbstractRecord] = Field(default_factory=list)
    abstract_attempts: list[AbstractAttempt] = Field(default_factory=list)
    authors: list[str] = Field(default_factory=list)
    year: int | None = Field(default=None, ge=1800, le=2200)
    published_date: date | None = None
    venue: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    url: HttpUrl | None = None
    pdf_urls: list[HttpUrl] = Field(default_factory=list)
    citation_count: int | None = Field(default=None, ge=0)
    search_query: str = Field(min_length=1)
    provenance: list[PaperProvenance] = Field(default_factory=list)
    matched_task_ids: list[str] = Field(default_factory=list)
    relevance: list[PaperRelevance] = Field(default_factory=list)

    @property
    def relevance_label(self) -> RelevanceLabel:
        priority = {RelevanceLabel.DIRECT: 3, RelevanceLabel.BACKGROUND: 2, RelevanceLabel.UNASSESSED: 1, RelevanceLabel.EXCLUDED: 0}
        return max((review.label for review in self.relevance), key=priority.__getitem__, default=RelevanceLabel.UNASSESSED)

    @field_validator("doi")
    @classmethod
    def normalize_doi(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I)
        return value.casefold() or None

    @model_validator(mode="after")
    def preserve_origin(self) -> "Paper":
        origin = PaperProvenance(source=self.source, source_id=self.source_id, url=self.url, search_query=self.search_query)
        if origin not in self.provenance:
            self.provenance.append(origin)
        return self


class SearchAttempt(BaseModel):
    source: str
    query: str
    result_count: int = 0
    error: str | None = None
    elapsed_ms: float = Field(ge=0)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    original_query: str | None = None
    provider_query: str | None = None
    strategy: Literal["primary", "topic_fallback"] = "primary"
    skipped: bool = False


class SearchResult(BaseModel):
    task_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    queries: list[str] = Field(default_factory=list)
    papers: list[Paper] = Field(default_factory=list)
    source_failures: dict[str, str] = Field(default_factory=dict)
    attempts: list[SearchAttempt] = Field(default_factory=list)
    status: Literal["completed", "partial", "failed"] = "completed"
    filters: SearchFilters = Field(default_factory=SearchFilters)
    availability: list[SourceAvailability] = Field(default_factory=list)
    relevance_calls: list[dict] = Field(default_factory=list)
    relevance_errors: list[str] = Field(default_factory=list)
    ranking_calls: list[dict] = Field(default_factory=list)
    ranking_errors: list[str] = Field(default_factory=list)
    ranking_method: str = 'legacy'
