"""Validated data exchanged by research agents."""

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ResearchTask(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    objective: str = Field(min_length=1)

    # 대응되는 요구사항 id 추가하기
    requirement_ids: list[str] = Field(
        default_factory = list
    )

    @field_validator("id", "title", "objective")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

# 별도 필수 조사 항목 스키마 정의하기
class ResearchRequirement(BaseModel):
    id: str
    name: str
    description: str
    acceptance_criteria: list[str] # 어떤 내용이 조사계획에 포함돼야 해당 요구사항을 충족한 것으로 판단할 지 정의하는 항목

class ResearchPlan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    original_query: str = Field(min_length=1)
    research_goal: str = Field(min_length=1)
    tasks: list[ResearchTask] = Field(min_length=3, max_length=6)

    @field_validator("original_query", "research_goal")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @model_validator(mode="after")
    def task_ids_must_be_unique(self) -> "ResearchPlan":
        ids = [task.id for task in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("research task IDs must be unique")
        return self
