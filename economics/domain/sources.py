"""Validated provenance for one exact Economics question and mark scheme."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re

from economics.domain.papers import PaperCode, QuestionNumber


_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_VERIFICATION_STATUSES = frozenset({"unverified", "verified", "rejected"})
_SESSION_CODES = frozenset({"m", "s", "w"})


def _validate_paper_code(value: PaperCode) -> None:
    if type(value) is not PaperCode:
        raise ValueError("paper_code must be an exact PaperCode")
    if (
        value.subject != "9708"
        or type(value.year) is not int
        or not 2000 <= value.year <= 2099
        or value.session not in _SESSION_CODES
        or type(value.paper) is not int
        or not 1 <= value.paper <= 9
        or type(value.variant) is not int
        or not 1 <= value.variant <= 9
    ):
        raise ValueError("paper_code is not a valid Cambridge 9708 identifier")


def _validate_question_number(value: QuestionNumber) -> None:
    if type(value) is not QuestionNumber:
        raise ValueError("question_number must be an exact QuestionNumber")
    try:
        parsed = QuestionNumber.parse(value.canonical)
    except ValueError as exc:
        raise ValueError("question_number is invalid") from exc
    if parsed != value:
        raise ValueError("question_number must use its canonical form")


def _validate_pages(name: str, pages: tuple[int, ...]) -> None:
    if type(pages) is not tuple or not pages:
        raise ValueError(f"{name} must be a non-empty tuple of page numbers")
    if any(type(page) is not int or page < 1 for page in pages):
        raise ValueError(f"{name} must contain positive 1-based page numbers")
    if tuple(sorted(set(pages))) != pages:
        raise ValueError(f"{name} must be sorted and contain no duplicates")


def _validate_text(name: str, value: str, *, required: bool) -> None:
    if type(value) is not str or (required and not value.strip()):
        qualifier = "non-empty " if required else ""
        raise ValueError(f"{name} must be a {qualifier}string")


@dataclass(frozen=True)
class QuestionSourcePack:
    """Immutable source evidence for a complete Economics question subpart."""

    paper_code: PaperCode
    question_number: QuestionNumber
    question_text: str
    max_mark: int | None
    qp_pages: tuple[int, ...]
    ms_pages: tuple[int, ...]
    generic_mark_scheme_text: str
    mark_scheme_text: str
    indicative_content: str
    guidance: str
    qp_sha256: str
    ms_sha256: str
    parser_version: str
    confidence: float
    verification_status: str = "unverified"

    def __post_init__(self) -> None:
        _validate_paper_code(self.paper_code)
        _validate_question_number(self.question_number)
        _validate_text("question_text", self.question_text, required=True)
        if self.max_mark is not None and (
            type(self.max_mark) is not int or self.max_mark < 1
        ):
            raise ValueError("max_mark must be a positive integer or None")
        _validate_pages("qp_pages", self.qp_pages)
        _validate_pages("ms_pages", self.ms_pages)
        _validate_text(
            "generic_mark_scheme_text",
            self.generic_mark_scheme_text,
            required=False,
        )
        _validate_text("mark_scheme_text", self.mark_scheme_text, required=True)
        _validate_text("indicative_content", self.indicative_content, required=False)
        _validate_text("guidance", self.guidance, required=False)
        for name, value in (
            ("qp_sha256", self.qp_sha256),
            ("ms_sha256", self.ms_sha256),
        ):
            if type(value) is not str or _SHA256_PATTERN.fullmatch(value) is None:
                raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
        _validate_text("parser_version", self.parser_version, required=True)
        if (
            type(self.confidence) not in (int, float)
            or not math.isfinite(self.confidence)
            or not 0 <= self.confidence <= 1
        ):
            raise ValueError("confidence must be a finite number from 0 to 1")
        if self.verification_status not in _VERIFICATION_STATUSES:
            raise ValueError(
                "verification_status must be unverified, verified, or rejected"
            )

    @property
    def generic_guidance(self) -> str:
        """Alias used by callers that describe AO/level text as guidance."""

        return self.generic_mark_scheme_text

    @property
    def question_paper_pages(self) -> tuple[int, ...]:
        return self.qp_pages

    @property
    def mark_scheme_pages(self) -> tuple[int, ...]:
        return self.ms_pages
