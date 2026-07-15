"""Strict immutable contracts for the three Economics grading passes."""

from __future__ import annotations

import math
from typing import Annotated, Literal, Protocol, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator


MAX_EVIDENCE_ITEMS = 20
MAX_AO_GROUNDING_ITEMS = 10
MAX_FEEDBACK_ITEMS = 10
MAX_REVIEW_ISSUES = 20
MAX_CONSISTENCY_ISSUES = 128
MIN_STUDENT_QUOTE_CHARS = 8
MAX_STUDENT_QUOTE_CHARS = 500
MAX_RUBRIC_REFERENCE_CHARS = 500
MAX_EVIDENCE_ITEM_CHARS = 1_000
MAX_FEEDBACK_ITEM_CHARS = 1_000
MAX_ISSUE_CHARS = 1_000

_EvidenceText = Annotated[
    str,
    Field(min_length=1, max_length=MAX_EVIDENCE_ITEM_CHARS),
]
_StudentQuote = Annotated[
    str,
    Field(
        min_length=MIN_STUDENT_QUOTE_CHARS,
        max_length=MAX_STUDENT_QUOTE_CHARS,
    ),
]
_RubricReference = Annotated[
    str,
    Field(min_length=1, max_length=MAX_RUBRIC_REFERENCE_CHARS),
]
_FeedbackText = Annotated[
    str,
    Field(min_length=1, max_length=MAX_FEEDBACK_ITEM_CHARS),
]
_IssueText = Annotated[
    str,
    Field(min_length=1, max_length=MAX_ISSUE_CHARS),
]


def _to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class StrictStructuredModel(BaseModel):
    """JSON-facing model that rejects coercion and unknown fields."""

    model_config = ConfigDict(
        alias_generator=_to_camel,
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        strict=True,
    )


def _require_non_empty_strings(values: tuple[str, ...]) -> tuple[str, ...]:
    if any(not value.strip() for value in values):
        raise ValueError("entries must be non-empty strings")
    return values


def _require_meaningful_student_quotes(values: tuple[str, ...]) -> tuple[str, ...]:
    if any(sum(character.isalnum() for character in value) < 3 for value in values):
        raise ValueError(
            "student quotes must contain at least three alphanumeric characters"
        )
    return values


class EvidenceOutput(StrictStructuredModel):
    """Pass-one observations only; deliberately contains no grading fields."""

    claims: tuple[_EvidenceText, ...] = Field(max_length=MAX_EVIDENCE_ITEMS)
    analysis_chains: tuple[_EvidenceText, ...] = Field(
        max_length=MAX_EVIDENCE_ITEMS
    )
    contextual_application: tuple[_EvidenceText, ...] = Field(
        max_length=MAX_EVIDENCE_ITEMS
    )
    evaluation: tuple[_EvidenceText, ...] = Field(max_length=MAX_EVIDENCE_ITEMS)
    judgement: tuple[_EvidenceText, ...] = Field(max_length=MAX_EVIDENCE_ITEMS)
    diagram_references: tuple[_EvidenceText, ...] = Field(
        max_length=MAX_EVIDENCE_ITEMS
    )
    student_quotes: tuple[_StudentQuote, ...] = Field(
        min_length=1,
        max_length=MAX_EVIDENCE_ITEMS,
    )

    @field_validator(
        "claims",
        "analysis_chains",
        "contextual_application",
        "evaluation",
        "judgement",
        "diagram_references",
        "student_quotes",
    )
    @classmethod
    def validate_entries(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_non_empty_strings(value)

    @field_validator("student_quotes")
    @classmethod
    def validate_student_quotes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_meaningful_student_quotes(value)


class AOJudgement(StrictStructuredModel):
    """One best-fit assessment-objective judgement with two-way grounding."""

    ao: Literal["AO1", "AO2", "AO3", "AO1+AO2"]
    mark: int = Field(ge=0)
    max_mark: int = Field(gt=0)
    level: str = Field(min_length=1, max_length=64)
    rationale: str = Field(min_length=1, max_length=4_000)
    student_evidence_quotes: tuple[_StudentQuote, ...] = Field(
        min_length=1,
        max_length=MAX_AO_GROUNDING_ITEMS,
    )
    rubric_references: tuple[_RubricReference, ...] = Field(
        min_length=1,
        max_length=MAX_AO_GROUNDING_ITEMS,
    )

    @field_validator(
        "level",
        "rationale",
    )
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value

    @field_validator("student_evidence_quotes", "rubric_references")
    @classmethod
    def validate_grounding(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_non_empty_strings(value)

    @field_validator("student_evidence_quotes")
    @classmethod
    def validate_student_quotes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_meaningful_student_quotes(value)


class OverallJudgement(StrictStructuredModel):
    """Model-recommended whole-response best-fit outcome."""

    awarded: int = Field(ge=0)
    max_mark: int = Field(alias="max", gt=0)
    level: str = Field(min_length=1, max_length=64)

    @field_validator("level")
    @classmethod
    def validate_level(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("level must not be blank")
        return value


class RubricOutput(StrictStructuredModel):
    """Pass-two AO and whole-response marking recommendation."""

    ao_judgements: tuple[AOJudgement, ...] = Field(min_length=2, max_length=3)
    overall: OverallJudgement
    strengths: tuple[_FeedbackText, ...] = Field(
        min_length=1,
        max_length=MAX_FEEDBACK_ITEMS,
    )
    limiting_factors: tuple[_FeedbackText, ...] = Field(
        min_length=1,
        max_length=MAX_FEEDBACK_ITEMS,
    )
    improvement_actions: tuple[_FeedbackText, ...] = Field(
        min_length=1,
        max_length=MAX_FEEDBACK_ITEMS,
    )

    @field_validator("strengths", "limiting_factors", "improvement_actions")
    @classmethod
    def validate_feedback(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_non_empty_strings(value)


Confidence = Literal["high", "medium", "low"]


class ReviewOutput(StrictStructuredModel):
    """Pass-three model review, retained independently of service checks."""

    is_consistent: bool
    issues: tuple[_IssueText, ...] = Field(max_length=MAX_REVIEW_ISSUES)
    confidence: Confidence

    @field_validator("issues")
    @classmethod
    def validate_issues(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _require_non_empty_strings(value)


class GradeProvenance(StrictStructuredModel):
    """Immutable identifiers needed to reproduce or audit one recommendation."""

    paper_canonical: str = Field(min_length=1)
    question_number: str = Field(min_length=1)
    qp_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ms_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parser_version: str = Field(min_length=1, max_length=128)
    source_verification_status: Literal["verified", "unverified"]
    source_confidence: float = Field(ge=0, le=1)
    source_confirmation: bool
    ocr_status: str = Field(min_length=1, max_length=64)
    strategy_version: str = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=128)
    model_version: str = Field(min_length=1, max_length=128)
    essay_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "paper_canonical",
        "question_number",
        "parser_version",
        "ocr_status",
        "strategy_version",
        "prompt_version",
        "model_version",
    )
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("provenance text must not be blank")
        return value

    @field_validator("source_confidence")
    @classmethod
    def validate_finite_confidence(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("source confidence must be finite")
        return value


class EssayGrade(StrictStructuredModel):
    """Immutable grade containing all three raw structured model outputs."""

    evidence: EvidenceOutput
    rubric: RubricOutput
    review: ReviewOutput
    final_mark: int = Field(ge=0)
    max_mark: int = Field(gt=0)
    level: str = Field(min_length=1, max_length=64)
    needs_review: bool
    confidence: Confidence
    consistency_issues: tuple[_IssueText, ...] = Field(
        max_length=MAX_CONSISTENCY_ISSUES
    )
    provenance: GradeProvenance

    @field_validator("level")
    @classmethod
    def validate_final_level(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("level must not be blank")
        return value

    @field_validator("consistency_issues")
    @classmethod
    def validate_consistency_issues(
        cls,
        value: tuple[str, ...],
    ) -> tuple[str, ...]:
        return _require_non_empty_strings(value)

    @property
    def evidence_output(self) -> EvidenceOutput:
        return self.evidence

    @property
    def rubric_output(self) -> RubricOutput:
        return self.rubric

    @property
    def review_output(self) -> ReviewOutput:
        return self.review


ResponseModel = TypeVar("ResponseModel", bound=StrictStructuredModel)
GradingStage = Literal["evidence", "rubric", "review"]


class StructuredModelClient(Protocol):
    """Minimal injected boundary for deterministic structured generation."""

    @property
    def model_version(self) -> str:
        ...

    def generate(
        self,
        stage: GradingStage,
        prompt: str,
        response_model: type[ResponseModel],
    ) -> object:
        ...
