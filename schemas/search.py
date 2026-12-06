"""Search plans generated from the full research question and Planner tasks."""

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_QUERY_CHARACTERS = 200
SearchQueryText = Annotated[str, Field(min_length=1, max_length=MAX_QUERY_CHARACTERS)]


class TaskSearchQueries(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    task_id: str = Field(min_length=1)
    queries: list[SearchQueryText] = Field(min_length=1, max_length=2)

    @field_validator("queries", mode="before")
    @classmethod
    def normalize_whitespace(cls, values):
        # Apply the same budget to canonical queries and expose it in JSON schema.
        if isinstance(values, (list, tuple)):
            return [" ".join(value.split()) if isinstance(value, str) else value for value in values]
        return values

    @field_validator("queries")
    @classmethod
    def clean_queries(cls, values: list[str]) -> list[str]:
        queries = [" ".join(value.split()) for value in values]
        if any(not re.search(r"[A-Za-z]", query) or re.search(r"[가-힣]", query) for query in queries):
            raise ValueError("Use English scholarly search terms.")
        if len({query.casefold() for query in queries}) != len(queries):
            raise ValueError("Queries for a task must be distinct.")
        return queries


class SearchQueryPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tasks: list[TaskSearchQueries] = Field(min_length=1, max_length=6)
    subject_terms: list[str] = Field(default_factory=list, max_length=3)

    @field_validator("subject_terms")
    @classmethod
    def valid_subject_terms(cls, values: list[str]) -> list[str]:
        terms = [" ".join(value.split()) for value in values]
        if any(not re.fullmatch(r"[A-Za-z0-9 +-]+", term) or not re.search(r"[A-Za-z]", term) or not 1 <= len(term.split()) <= 8 for term in terms):
            raise ValueError("Subject terms must be concise English keyword phrases.")
        if len({term.casefold() for term in terms}) != len(terms):
            raise ValueError("Subject terms must be distinct.")
        return terms

    @model_validator(mode="after")
    def unique_task_ids(self) -> "SearchQueryPlan":
        ids = [task.task_id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("Search task IDs must be unique.")
        return self
