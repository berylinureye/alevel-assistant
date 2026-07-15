"""Typed public request and response contracts for the Economics API."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from economics.grading.models import (
    AOJudgement,
    EvidenceOutput,
    GradeProvenance,
    ReviewOutput,
)


def _to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    """Base model that exposes camelCase JSON while accepting Python names."""

    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        extra="forbid",
    )


class StrictRequestModel(BaseModel):
    """CamelCase-only input model with coercion and unknown fields disabled."""

    model_config = ConfigDict(
        alias_generator=_to_camel,
        extra="forbid",
        hide_input_in_errors=True,
        loc_by_alias=True,
        populate_by_name=False,
        strict=True,
        validate_by_alias=True,
        validate_by_name=False,
    )


class SourceProvenanceResponse(ApiModel):
    paper_canonical: str
    question_number: str
    qp_sha256: str
    ms_sha256: str
    question_paper_pages: list[int]
    mark_scheme_pages: list[int]
    parser_version: str
    confidence: float = Field(ge=0, le=1)
    verification_status: Literal["unverified", "verified"]
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class SourceSnapshotRequest(StrictRequestModel):
    """Exact source state that the teacher previewed before grading."""

    paper_canonical: str = Field(min_length=1, max_length=32)
    question_number: str = Field(min_length=1, max_length=16)
    qp_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ms_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    question_paper_pages: list[int] = Field(min_length=1, max_length=100)
    mark_scheme_pages: list[int] = Field(min_length=1, max_length=100)
    parser_version: str = Field(min_length=1, max_length=128)
    confidence: float = Field(ge=0, le=1)
    verification_status: Literal["unverified", "verified"]
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("question_paper_pages", "mark_scheme_pages")
    @classmethod
    def require_canonical_pages(cls, value: list[int]) -> list[int]:
        if any(type(page) is not int or page < 1 for page in value):
            raise ValueError("pages must be positive strict integers")
        if value != sorted(set(value)):
            raise ValueError("pages must be strictly increasing and unique")
        return value


class ResolveResponse(ApiModel):
    status: Literal["resolved", "requires_confirmation"]
    requires_confirmation: bool
    question_text: str
    max_mark: Optional[int]
    generic_mark_scheme_text: str
    mark_scheme_text: str
    indicative_content: str
    guidance: str
    provenance: SourceProvenanceResponse


class ErrorPayload(ApiModel):
    code: str
    message: str
    details: dict[str, Any]


class ErrorResponse(ApiModel):
    error: ErrorPayload


class MarkingRunCreateRequest(StrictRequestModel):
    paper_code: str = Field(min_length=1, max_length=32)
    question_number: str = Field(min_length=1, max_length=16)
    essay_text: str = Field(min_length=20, max_length=50_000)
    strategy_version: Literal["economics-essay-v1"]
    source_confirmation: bool
    source_snapshot: SourceSnapshotRequest
    ocr_status: Literal["not_applicable", "confirmed"]


class TeacherReviewCreateRequest(StrictRequestModel):
    teacher_mark: int = Field(ge=0)
    reason: str = Field(min_length=10, max_length=2_000)
    essay_text: str = Field(min_length=20, max_length=50_000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value: object) -> object:
        return value.strip() if type(value) is str else value


class TeacherReviewResponse(ApiModel):
    review_id: str
    run_id: str
    sequence: int
    created_at: str
    teacher_mark: int
    reason: str


class MarkingRunResponse(ApiModel):
    run_id: str
    created_at: str
    paper_code: str
    paper_canonical: str
    question_number: str
    awarded_mark: int
    max_mark: int
    overall_level: str
    needs_review: bool
    confidence: Literal["high", "medium", "low"]
    ao_judgements: tuple[AOJudgement, ...]
    strengths: tuple[str, ...]
    limiting_factors: tuple[str, ...]
    improvement_actions: tuple[str, ...]
    evidence: EvidenceOutput
    model_review: ReviewOutput
    consistency_issues: tuple[str, ...]
    provenance: GradeProvenance
    teacher_reviews: tuple[TeacherReviewResponse, ...]


__all__ = [
    "ApiModel",
    "ErrorPayload",
    "ErrorResponse",
    "MarkingRunCreateRequest",
    "MarkingRunResponse",
    "ResolveResponse",
    "SourceProvenanceResponse",
    "SourceSnapshotRequest",
    "StrictRequestModel",
    "TeacherReviewCreateRequest",
    "TeacherReviewResponse",
]
