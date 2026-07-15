"""Typed public response contracts for the Economics API."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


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
