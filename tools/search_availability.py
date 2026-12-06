"""API availability counts normal responses, including zero hits, independently of relevance."""

from pydantic import BaseModel, Field, computed_field


class SourceAvailability(BaseModel):
    source: str
    requests: int = 0
    successes: int = 0
    failures: int = 0
    empty_responses: int = 0
    skipped: int = 0
    elapsed_ms: float = 0
    error_counts: dict[str, int] = Field(default_factory=dict)

    @computed_field
    @property
    def success_rate(self) -> float | None:
        return self.successes / self.requests if self.requests else None


def error_category(message: str) -> str:
    text = message.casefold()
    if '429' in text:
        return 'rate_limited'
    if 'timeout' in text or 'timed out' in text:
        return 'timeout'
    if 'http' in text:
        return 'http_error'
    if 'network' in text or 'connection' in text:
        return 'network_error'
    return 'response_or_provider_error'


def summarize_availability(attempts) -> list[SourceAvailability]:
    rows = {}
    for attempt in attempts:
        row = rows.setdefault(attempt.source, SourceAvailability(source=attempt.source))
        if getattr(attempt, 'skipped', False):
            row.skipped += 1
            continue
        row.requests += 1
        row.elapsed_ms += attempt.elapsed_ms
        if attempt.error is None:
            row.successes += 1
            row.empty_responses += int(attempt.result_count == 0)
        else:
            row.failures += 1
            category = error_category(attempt.error)
            row.error_counts[category] = row.error_counts.get(category, 0) + 1
    return list(rows.values())
