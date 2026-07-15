"""Deterministic routes for exact Economics paper resolution."""

from __future__ import annotations

from pathlib import Path
import stat
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack

from .schemas import (
    ErrorPayload,
    ErrorResponse,
    ResolveResponse,
    SourceProvenanceResponse,
)


router = APIRouter(prefix="/api/v1/economics", tags=["economics"])


class ResolveApiError(Exception):
    """A safe, structured API failure with an intentional HTTP status."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, object],
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response = ErrorResponse(
            error=ErrorPayload(code=code, message=message, details=details)
        )


def get_repository(request: Request) -> CorpusRepository:
    """Return an injected repository, creating the default only on first use."""

    repository = request.app.state.economics_repository
    if repository is None:
        repository = request.app.state.economics_repository_factory()
        request.app.state.economics_repository = repository
    return repository


def _parse_identifiers(
    paper_code: str,
    question_number: str,
) -> tuple[PaperCode, QuestionNumber]:
    try:
        parsed_paper = PaperCode.parse(paper_code)
    except ValueError as exc:
        raise ResolveApiError(
            400,
            "invalid_input",
            "The paper code or question number is invalid.",
            {"fields": ["paperCode"]},
        ) from exc
    try:
        parsed_question = QuestionNumber.parse(question_number)
    except ValueError as exc:
        raise ResolveApiError(
            400,
            "invalid_input",
            "The paper code or question number is invalid.",
            {"fields": ["questionNumber"]},
        ) from exc
    return parsed_paper, parsed_question


def _canonical_asset_paths(
    corpus_root: Path,
    paper_code: PaperCode,
) -> dict[str, Path]:
    filename_prefix = (
        f"{paper_code.subject}_{paper_code.session}"
        f"{paper_code.year % 100:02d}"
    )
    paper_directory = (
        Path(corpus_root) / paper_code.subject / str(paper_code.year)
    )
    suffix = f"{paper_code.paper}{paper_code.variant}.pdf"
    return {
        "qp": paper_directory / f"{filename_prefix}_qp_{suffix}",
        "ms": paper_directory / f"{filename_prefix}_ms_{suffix}",
    }


def _is_regular_nonsymlink(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    return stat.S_ISREG(mode) and not stat.S_ISLNK(mode)


def _source_response(pack: QuestionSourcePack) -> ResolveResponse:
    requires_confirmation = (
        pack.verification_status != "verified" or pack.confidence < 0.8
    )
    return ResolveResponse(
        status=(
            "requires_confirmation" if requires_confirmation else "resolved"
        ),
        requires_confirmation=requires_confirmation,
        question_text=pack.question_text,
        max_mark=pack.max_mark,
        generic_mark_scheme_text=pack.generic_mark_scheme_text,
        mark_scheme_text=pack.mark_scheme_text,
        indicative_content=pack.indicative_content,
        guidance=pack.guidance,
        provenance=SourceProvenanceResponse(
            paper_canonical=pack.paper_code.canonical,
            question_number=pack.question_number.canonical,
            qp_sha256=pack.qp_sha256,
            ms_sha256=pack.ms_sha256,
            question_paper_pages=list(pack.qp_pages),
            mark_scheme_pages=list(pack.ms_pages),
            parser_version=pack.parser_version,
            confidence=pack.confidence,
            verification_status=pack.verification_status,
        ),
    )


@router.get(
    "/papers/resolve",
    response_model=ResolveResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
    },
)
def resolve_paper_question(
    paper_code: Annotated[str, Query(min_length=1, max_length=32)],
    question_number: Annotated[str, Query(min_length=1, max_length=16)],
    repository: Annotated[CorpusRepository, Depends(get_repository)],
) -> ResolveResponse:
    """Resolve one exact local QP/MS source pack without semantic fallback."""

    code, number = _parse_identifiers(paper_code, question_number)
    available = repository.available_question_numbers(code)
    pack = repository.resolve(code, number)

    asset_paths = _canonical_asset_paths(repository.corpus_root, code)
    missing_assets = [
        asset_type
        for asset_type, path in asset_paths.items()
        if not _is_regular_nonsymlink(path)
    ]
    paper_is_indexed = bool(available) or pack is not None

    if missing_assets:
        if len(missing_assets) == 2 and not paper_is_indexed:
            raise ResolveApiError(
                404,
                "paper_not_found",
                "No Economics paper was found for the supplied paper code.",
                {"paperCanonical": code.canonical},
            )
        raise ResolveApiError(
            409,
            "source_incomplete",
            "The exact question paper and mark scheme pair is incomplete.",
            {
                "paperCanonical": code.canonical,
                "missingAssets": missing_assets,
            },
        )

    if not paper_is_indexed:
        raise ResolveApiError(
            409,
            "source_not_indexed",
            "The exact source pair is present but has not been indexed.",
            {"paperCanonical": code.canonical},
        )

    if pack is None:
        raise ResolveApiError(
            404,
            "question_not_found",
            "The full question number was not found for this paper.",
            {
                "paperCanonical": code.canonical,
                "questionNumber": number.canonical,
                "availableQuestionNumbers": [
                    item.canonical for item in available
                ],
            },
        )

    if pack.verification_status == "rejected":
        raise ResolveApiError(
            409,
            "source_rejected",
            "The exact source pack was rejected during review.",
            {
                "paperCanonical": code.canonical,
                "questionNumber": number.canonical,
                "verificationStatus": pack.verification_status,
            },
        )

    return _source_response(pack)
