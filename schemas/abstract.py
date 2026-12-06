"""Auditable evidence enrichment, independent of paper search availability."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


class AbstractRecord(BaseModel):
    source: str
    url: str
    method: str
    doi: str | None = None
    title: str
    text: str
    sha256: str
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AbstractAttempt(BaseModel):
    source: str
    url: str
    status: Literal["found", "not_provided", "identity_mismatch", "fetch_failed", "unsupported", "cache_hit", "budget_exceeded"]
    detail: str = ""
    elapsed_ms: float = 0

