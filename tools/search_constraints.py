"""Conservative date constraints extracted from explicit user/task wording."""

import calendar
from datetime import date, datetime
import re
from zoneinfo import ZoneInfo

from pydantic import BaseModel, model_validator


class SearchFilters(BaseModel):
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def valid_range(self) -> "SearchFilters":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("Search date constraints have an empty intersection.")
        return self


def infer_date_filters(*texts: str, today: date | None = None) -> SearchFilters:
    """Intersect explicit ranges/last-N-years; never invent a date for an unspecified scope."""
    today = today or datetime.now(ZoneInfo("Asia/Seoul")).date()
    starts, ends = [], []
    for text in texts:
        recent = re.search(r"최근\s*(\d{1,2})\s*년|last\s+(\d{1,2})\s+years?", text, re.I)
        if recent:
            years = int(recent.group(1) or recent.group(2))
            if years < 1:
                raise ValueError("A relative year range must be positive.")
            year = today.year - years
            starts.append(date(year, today.month, min(today.day, calendar.monthrange(year, today.month)[1])))
            ends.append(today)
        dates = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if len(dates) >= 2:
            starts.append(date.fromisoformat(dates[0]))
            ends.append(date.fromisoformat(dates[1]))
            continue
        if len(dates) == 1:
            value = date.fromisoformat(dates[0])
            if re.search(r"(?:since|from)\s*" + re.escape(dates[0]), text, re.I) or re.search(re.escape(dates[0]) + r"\s*(?:이후|부터)", text):
                starts.append(value)
            if re.search(r"(?:until|through)\s*" + re.escape(dates[0]), text, re.I) or re.search(re.escape(dates[0]) + r"\s*(?:이전|까지)", text):
                ends.append(value)
            continue
        years = re.search(r"\b((?:19|20)\d{2})\s*(?:년\s*)?(?:-|–|~|부터|to|through)\s*((?:19|20)\d{2})(?!\d)", text, re.I)
        if years:
            starts.append(date(int(years.group(1)), 1, 1))
            ends.append(date(int(years.group(2)), 12, 31))
        for match in re.finditer(r"(?:since|from)\s+((?:19|20)\d{2})\b|((?:19|20)\d{2})\s*년?\s*(?:이후|부터)", text, re.I):
            starts.append(date(int(match.group(1) or match.group(2)), 1, 1))
        for match in re.finditer(r"(?:until|through)\s+((?:19|20)\d{2})\b|((?:19|20)\d{2})\s*년?\s*(?:이전|까지)", text, re.I):
            ends.append(date(int(match.group(1) or match.group(2)), 12, 31))
    return SearchFilters(start_date=max(starts) if starts else None, end_date=min(ends) if ends else None)


def date_eligibility(paper, filters: SearchFilters) -> str:
    if not filters.start_date and not filters.end_date:
        return "in_scope"
    if paper.published_date:
        if filters.start_date and paper.published_date < filters.start_date:
            return "out_of_scope"
        if filters.end_date and paper.published_date > filters.end_date:
            return "out_of_scope"
        return "in_scope"
    if paper.year is None:
        return "unknown"
    first, last = date(paper.year, 1, 1), date(paper.year, 12, 31)
    if (filters.start_date and last < filters.start_date) or (filters.end_date and first > filters.end_date):
        return "out_of_scope"
    if (filters.start_date and first < filters.start_date) or (filters.end_date and last > filters.end_date):
        return "unknown"
    return "in_scope"
