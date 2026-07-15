"""Exact source resolution and immutable Economics marking-run routes."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
import stat
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError

from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack
from economics.grading.models import EssayGrade
from economics.grading.service import (
    GradingInputError,
    GradingModelOutputError,
    GradingService,
)
from economics.persistence import (
    MarkingRunCorruptError,
    MarkingRunRecord,
    MarkingRunStore,
    MarkingRunValidationError,
    TeacherReviewRecord,
    TeacherReviewValidationError,
)

from .schemas import (
    ErrorPayload,
    ErrorResponse,
    MarkingRunCreateRequest,
    MarkingRunResponse,
    ResolveResponse,
    SourceProvenanceResponse,
    SourceSnapshotRequest,
    TeacherReviewCreateRequest,
    TeacherReviewResponse,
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


@dataclass(frozen=True)
class ExactSourceResolution:
    paper_code: PaperCode
    question_number: QuestionNumber
    pack: QuestionSourcePack


def get_repository(request: Request) -> CorpusRepository:
    """Return an injected repository, creating the default only on first use."""

    repository = request.app.state.economics_repository
    if repository is None:
        try:
            repository = request.app.state.economics_repository_factory()
        except (OSError, sqlite3.Error) as exc:
            raise _storage_unavailable() from exc
        request.app.state.economics_repository = repository
    return repository


def _get_run_store(request: Request) -> MarkingRunStore:
    """Create the local marking store only when a route actually needs it."""

    store = request.app.state.economics_run_store
    if store is None:
        store = request.app.state.economics_run_store_factory()
        request.app.state.economics_run_store = store
    return store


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
    paper_directory = Path(corpus_root) / paper_code.subject / str(paper_code.year)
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


def _is_real_directory(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    return stat.S_ISDIR(mode) and not stat.S_ISLNK(mode)


def _missing_assets(corpus_root: Path, paper_code: PaperCode) -> list[str]:
    root = Path(corpus_root)
    subject_directory = root / paper_code.subject
    paper_directory = subject_directory / str(paper_code.year)
    if not all(
        _is_real_directory(path)
        for path in (root, subject_directory, paper_directory)
    ):
        return ["qp", "ms"]
    return [
        asset_type
        for asset_type, path in _canonical_asset_paths(root, paper_code).items()
        if not _is_regular_nonsymlink(path)
    ]


def _raise_source_incomplete(
    paper_code: PaperCode,
    missing_assets: list[str],
) -> None:
    raise ResolveApiError(
        409,
        "source_incomplete",
        "The exact question paper and mark scheme pair is incomplete.",
        {
            "paperCanonical": paper_code.canonical,
            "missingAssets": missing_assets,
        },
    )


def _raise_source_stale(
    paper_code: PaperCode,
    question_number: QuestionNumber,
    reason: str,
) -> None:
    raise ResolveApiError(
        409,
        "source_stale",
        "The indexed source pack no longer matches the canonical assets.",
        {
            "paperCanonical": paper_code.canonical,
            "questionNumber": question_number.canonical,
            "reason": reason,
        },
    )


def _resolve_exact_source(
    repository: CorpusRepository,
    paper_code: str,
    question_number: str,
) -> ExactSourceResolution:
    """Resolve and integrity-check one exact pack for every consuming route."""

    code, number = _parse_identifiers(paper_code, question_number)
    try:
        available = repository.available_question_numbers(code)
        pack = repository.resolve(code, number)
    except (OSError, sqlite3.Error) as exc:
        raise _storage_unavailable() from exc
    except (TypeError, ValueError):
        _raise_source_stale(code, number, "index_corrupt")

    missing_assets = _missing_assets(repository.corpus_root, code)
    paper_is_indexed = bool(available) or pack is not None

    if missing_assets:
        if len(missing_assets) == 2 and not paper_is_indexed:
            raise ResolveApiError(
                404,
                "paper_not_found",
                "No Economics paper was found for the supplied paper code.",
                {"paperCanonical": code.canonical},
            )
        _raise_source_incomplete(code, missing_assets)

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
                "availableQuestionNumbers": [item.canonical for item in available],
            },
        )

    if pack.paper_code != code or pack.question_number != number:
        _raise_source_stale(code, number, "index_identity_mismatch")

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

    try:
        current_hashes = repository.current_asset_hashes(code)
    except ValueError:
        missing_assets = _missing_assets(repository.corpus_root, code)
        if missing_assets:
            _raise_source_incomplete(code, missing_assets)
        _raise_source_stale(code, number, "invalid_asset")
    except RuntimeError:
        _raise_source_stale(code, number, "integrity_unavailable")

    if (
        current_hashes.qp_sha256 != pack.qp_sha256
        or current_hashes.ms_sha256 != pack.ms_sha256
    ):
        _raise_source_stale(code, number, "hash_mismatch")

    return ExactSourceResolution(code, number, pack)


def _source_response(pack: QuestionSourcePack) -> ResolveResponse:
    requires_confirmation = (
        pack.verification_status != "verified" or pack.confidence < 0.8
    )
    return ResolveResponse(
        status="requires_confirmation" if requires_confirmation else "resolved",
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
            source_fingerprint=_source_fingerprint(pack),
        ),
    )


def _source_fingerprint(pack: QuestionSourcePack) -> str:
    """Hash every grading-relevant source field shown by the resolver."""

    payload = {
        "paperCanonical": pack.paper_code.canonical,
        "questionNumber": pack.question_number.canonical,
        "questionText": pack.question_text,
        "maxMark": pack.max_mark,
        "questionPaperPages": list(pack.qp_pages),
        "markSchemePages": list(pack.ms_pages),
        "genericMarkSchemeText": pack.generic_mark_scheme_text,
        "markSchemeText": pack.mark_scheme_text,
        "indicativeContent": pack.indicative_content,
        "guidance": pack.guidance,
        "qpSha256": pack.qp_sha256,
        "msSha256": pack.ms_sha256,
        "parserVersion": pack.parser_version,
        "confidence": pack.confidence,
        "verificationStatus": pack.verification_status,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _source_snapshot_matches(
    payload: SourceSnapshotRequest,
    pack: QuestionSourcePack,
) -> bool:
    return all(
        (
            payload.paper_canonical == pack.paper_code.canonical,
            payload.question_number == pack.question_number.canonical,
            payload.qp_sha256 == pack.qp_sha256,
            payload.ms_sha256 == pack.ms_sha256,
            tuple(payload.question_paper_pages) == pack.qp_pages,
            tuple(payload.mark_scheme_pages) == pack.ms_pages,
            payload.parser_version == pack.parser_version,
            payload.confidence == pack.confidence,
            payload.verification_status == pack.verification_status,
            payload.source_fingerprint == _source_fingerprint(pack),
        )
    )


def _validated_run_id(value: str) -> str:
    try:
        parsed = UUID(value)
    except (AttributeError, TypeError, ValueError) as exc:
        raise ResolveApiError(
            400,
            "invalid_input",
            "The marking run ID is invalid.",
            {"fields": ["runId"]},
        ) from exc
    if parsed.version != 4:
        raise ResolveApiError(
            400,
            "invalid_input",
            "The marking run ID is invalid.",
            {"fields": ["runId"]},
        )
    return str(parsed)


def _validated_grade(
    grade: object,
    *,
    pack: QuestionSourcePack,
    essay_text: str,
    strategy_version: str,
    source_confirmation: bool,
    ocr_status: str,
) -> EssayGrade:
    try:
        if type(grade) is not EssayGrade:
            raise TypeError("grade is not an exact EssayGrade")
        canonical = grade.model_dump_json(by_alias=True)
        validated = EssayGrade.model_validate_json(canonical, strict=True)
    except (TypeError, ValueError, ValidationError) as exc:
        raise GradingModelOutputError("grade failed strict validation") from exc

    provenance = validated.provenance
    expected_essay_hash = hashlib.sha256(essay_text.encode("utf-8")).hexdigest()
    uncertain = pack.verification_status != "verified" or pack.confidence < 0.8
    invariants = (
        provenance.paper_canonical == pack.paper_code.canonical,
        provenance.question_number == pack.question_number.canonical,
        provenance.qp_sha256 == pack.qp_sha256,
        provenance.ms_sha256 == pack.ms_sha256,
        provenance.parser_version == pack.parser_version,
        provenance.source_verification_status == pack.verification_status,
        provenance.source_confidence == pack.confidence,
        provenance.source_confirmation is source_confirmation,
        provenance.ocr_status == ocr_status,
        provenance.strategy_version == strategy_version,
        provenance.essay_sha256 == expected_essay_hash,
        pack.max_mark is not None and validated.max_mark == pack.max_mark,
        0 <= validated.final_mark <= validated.max_mark,
        validated.level == validated.rubric.overall.level,
        not uncertain or validated.needs_review,
    )
    if not all(invariants):
        raise GradingModelOutputError("grade provenance or invariants disagree")
    return validated


def _teacher_review_response(review: TeacherReviewRecord) -> TeacherReviewResponse:
    return TeacherReviewResponse(
        review_id=review.review_id,
        run_id=review.run_id,
        sequence=review.sequence,
        created_at=review.created_at,
        teacher_mark=review.teacher_mark,
        reason=review.reason,
    )


def _marking_run_response(record: MarkingRunRecord) -> MarkingRunResponse:
    grade = record.grade
    return MarkingRunResponse(
        run_id=record.run_id,
        created_at=record.created_at,
        paper_code=record.paper_code,
        paper_canonical=record.paper_canonical,
        question_number=record.question_number,
        awarded_mark=grade.final_mark,
        max_mark=grade.max_mark,
        overall_level=grade.level,
        needs_review=grade.needs_review,
        confidence=grade.confidence,
        ao_judgements=grade.rubric.ao_judgements,
        strengths=grade.rubric.strengths,
        limiting_factors=grade.rubric.limiting_factors,
        improvement_actions=grade.rubric.improvement_actions,
        evidence=grade.evidence,
        model_review=grade.review,
        consistency_issues=grade.consistency_issues,
        provenance=grade.provenance,
        teacher_reviews=tuple(
            _teacher_review_response(review) for review in record.teacher_reviews
        ),
    )


def _storage_unavailable() -> ResolveApiError:
    return ResolveApiError(
        503,
        "storage_unavailable",
        "The Economics storage service is unavailable.",
        {},
    )


def _marking_run_corrupt() -> ResolveApiError:
    return ResolveApiError(
        500,
        "marking_run_corrupt",
        "The stored marking run is corrupt.",
        {},
    )


def _marking_run_not_found() -> ResolveApiError:
    return ResolveApiError(
        404,
        "marking_run_not_found",
        "The marking run was not found.",
        {},
    )


@router.get(
    "/papers/resolve",
    response_model=ResolveResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def resolve_paper_question(
    paper_code: Annotated[str, Query(min_length=1, max_length=32)],
    question_number: Annotated[str, Query(min_length=1, max_length=16)],
    repository: Annotated[CorpusRepository, Depends(get_repository)],
) -> ResolveResponse:
    """Resolve one exact local QP/MS source pack without semantic fallback."""

    resolution = _resolve_exact_source(repository, paper_code, question_number)
    return _source_response(resolution.pack)


@router.post(
    "/marking-runs",
    response_model=MarkingRunResponse,
    status_code=201,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        502: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def create_marking_run(
    payload: MarkingRunCreateRequest,
    request: Request,
    repository: Annotated[CorpusRepository, Depends(get_repository)],
) -> MarkingRunResponse:
    resolution = _resolve_exact_source(
        repository,
        payload.paper_code,
        payload.question_number,
    )
    pack = resolution.pack
    if not _source_snapshot_matches(payload.source_snapshot, pack):
        raise ResolveApiError(
            409,
            "source_changed",
            "The displayed source no longer matches the resolved source.",
            {
                "paperCanonical": resolution.paper_code.canonical,
                "questionNumber": resolution.question_number.canonical,
            },
        )
    uncertain = pack.verification_status != "verified" or pack.confidence < 0.8
    if uncertain and not payload.source_confirmation:
        raise ResolveApiError(
            409,
            "source_confirmation_required",
            "This source requires explicit confirmation before grading.",
            {
                "paperCanonical": resolution.paper_code.canonical,
                "questionNumber": resolution.question_number.canonical,
            },
        )

    grading_service: GradingService | None = request.app.state.economics_grading_service
    if grading_service is None:
        raise ResolveApiError(
            503,
            "model_not_configured",
            "No Economics grading model is configured.",
            {},
        )

    try:
        generated = grading_service.grade(
            pack,
            payload.essay_text,
            payload.strategy_version,
            source_confirmed=payload.source_confirmation,
            ocr_status=payload.ocr_status,
        )
        grade = _validated_grade(
            generated,
            pack=pack,
            essay_text=payload.essay_text,
            strategy_version=payload.strategy_version,
            source_confirmation=payload.source_confirmation,
            ocr_status=payload.ocr_status,
        )
    except GradingInputError as exc:
        raise ResolveApiError(
            422,
            "grading_input_invalid",
            "The grading input could not be processed.",
            {},
        ) from exc
    except GradingModelOutputError as exc:
        raise ResolveApiError(
            502,
            "invalid_model_output",
            "The grading model returned an invalid result.",
            {},
        ) from exc
    except Exception as exc:
        raise ResolveApiError(
            502,
            "grading_model_failed",
            "The Economics grading model failed.",
            {},
        ) from exc

    try:
        store = _get_run_store(request)
        record = store.create(resolution.paper_code, payload.essay_text, grade)
    except MarkingRunValidationError as exc:
        raise ResolveApiError(
            502,
            "invalid_model_output",
            "The grading model returned an invalid result.",
            {},
        ) from exc
    except (OSError, sqlite3.Error) as exc:
        raise _storage_unavailable() from exc
    return _marking_run_response(record)


@router.get(
    "/marking-runs/{run_id}",
    response_model=MarkingRunResponse,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def get_marking_run(run_id: str, request: Request) -> MarkingRunResponse:
    normalized_run_id = _validated_run_id(run_id)
    try:
        record = _get_run_store(request).get(normalized_run_id)
    except MarkingRunCorruptError as exc:
        raise _marking_run_corrupt() from exc
    except (OSError, sqlite3.Error) as exc:
        raise _storage_unavailable() from exc
    if record is None:
        raise _marking_run_not_found()
    return _marking_run_response(record)


@router.post(
    "/marking-runs/{run_id}/teacher-review",
    response_model=TeacherReviewResponse,
    status_code=201,
    responses={
        400: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
def append_teacher_review(
    run_id: str,
    payload: TeacherReviewCreateRequest,
    request: Request,
) -> TeacherReviewResponse:
    normalized_run_id = _validated_run_id(run_id)
    try:
        review = _get_run_store(request).append_teacher_review(
            normalized_run_id,
            payload.teacher_mark,
            payload.reason,
            payload.essay_text,
        )
    except TeacherReviewValidationError as exc:
        raise ResolveApiError(
            400,
            "invalid_input",
            "Invalid teacher review body.",
            {"fields": ["teacherMark", "reason", "essayText"]},
        ) from exc
    except MarkingRunCorruptError as exc:
        raise _marking_run_corrupt() from exc
    except (OSError, sqlite3.Error) as exc:
        raise _storage_unavailable() from exc
    if review is None:
        raise _marking_run_not_found()
    return _teacher_review_response(review)


__all__ = [
    "ExactSourceResolution",
    "ResolveApiError",
    "get_repository",
    "router",
]
