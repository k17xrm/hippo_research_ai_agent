"""Claim-level source criticism and next-action decisions."""
from typing import Literal
from pydantic import BaseModel, Field, model_validator

Action = Literal['pass', 'reanalyze', 'search_again', 'defer']

class CriticClaim(BaseModel):
    claim_id: str
    text: str
    evidence_paper_ids: list[str]

class CriticCase(BaseModel):
    case_id: str
    investigation_state: str
    paper_ids: list[str]
    claims: list[CriticClaim] = Field(min_length=1)

class CriticEvidence(BaseModel):
    paper_id: str
    page: int = Field(ge=1)
    quote: str = Field(min_length=8)

class CriticVerdict(BaseModel):
    claim_id: str
    error_type: Literal['none', 'endpoint_mismatch', 'unit_mismatch',
                        'missing_comparison_evidence', 'insufficient_evidence_after_budget',
                        'invalid_cross_study_comparison', 'false_citation', 'other']
    action: Action
    reason: str
    evidence: list[CriticEvidence] = Field(default_factory=list)

    @model_validator(mode='after')
    def consistent(self):
        if (self.error_type == 'none') != (self.action == 'pass'):
            raise ValueError('Use none if and only if the action is pass.')
        return self

class CriticDraft(BaseModel):
    verdicts: list[CriticVerdict]

class CriticResult(BaseModel):
    case_id: str
    verdicts: list[CriticVerdict]
    source_hashes: dict[str, str]
    warnings: list[str] = Field(default_factory=list)
    normalizations: list[dict] = Field(default_factory=list)
    call: dict | None = None
