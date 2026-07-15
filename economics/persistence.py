"""Immutable SQLite persistence for audited Economics marking runs."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sqlite3
from uuid import UUID, uuid4

from pydantic import ValidationError

from economics.domain.papers import PaperCode, QuestionNumber
from economics.grading.models import EssayGrade
from economics.grading.privacy import (
    iter_private_content_strings,
    normalise_private_text,
    reconstructs_complete_essay,
    reconstructs_complete_essay_from_values,
)


MAX_CANONICAL_GRADE_BYTES = 256 * 1024
MIN_ESSAY_CHARS = 20
MAX_ESSAY_CHARS = 50_000
MIN_REVIEW_REASON_CHARS = 10
MAX_REVIEW_REASON_CHARS = 2_000

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SESSION_LABELS = {"m": "F/M", "s": "M/J", "w": "O/N"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS marking_runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    paper_code TEXT NOT NULL,
    paper_canonical TEXT NOT NULL,
    question_number TEXT NOT NULL,
    essay_sha256 TEXT NOT NULL,
    essay_word_count INTEGER NOT NULL CHECK (essay_word_count >= 0),
    essay_character_count INTEGER NOT NULL CHECK (essay_character_count >= 0),
    ocr_status TEXT NOT NULL
        CHECK (ocr_status IN ('not_applicable', 'confirmed')),
    qp_sha256 TEXT NOT NULL,
    ms_sha256 TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    source_verification_status TEXT NOT NULL
        CHECK (source_verification_status IN ('verified', 'unverified')),
    source_confidence REAL NOT NULL
        CHECK (source_confidence >= 0 AND source_confidence <= 1),
    source_confirmation INTEGER NOT NULL CHECK (source_confirmation IN (0, 1)),
    strategy_version TEXT NOT NULL
        CHECK (strategy_version = 'economics-essay-v1'),
    prompt_version TEXT NOT NULL,
    model_version TEXT NOT NULL,
    max_mark INTEGER NOT NULL CHECK (max_mark > 0),
    grade_json TEXT NOT NULL
        CHECK (length(CAST(grade_json AS BLOB)) <= 262144)
);

CREATE TABLE IF NOT EXISTS teacher_reviews (
    review_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES marking_runs(run_id) ON DELETE RESTRICT,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    created_at TEXT NOT NULL,
    teacher_mark INTEGER NOT NULL CHECK (teacher_mark >= 0),
    reason TEXT NOT NULL
        CHECK (
            reason = trim(reason)
            AND length(reason) BETWEEN 10 AND 2000
        ),
    UNIQUE (run_id, sequence)
);

CREATE TRIGGER IF NOT EXISTS marking_runs_no_update
BEFORE UPDATE ON marking_runs
BEGIN
    SELECT RAISE(ABORT, 'marking runs are immutable');
END;

CREATE TRIGGER IF NOT EXISTS marking_runs_no_delete
BEFORE DELETE ON marking_runs
BEGIN
    SELECT RAISE(ABORT, 'marking runs are immutable');
END;

CREATE TRIGGER IF NOT EXISTS teacher_reviews_no_update
BEFORE UPDATE ON teacher_reviews
BEGIN
    SELECT RAISE(ABORT, 'teacher reviews are immutable');
END;

CREATE TRIGGER IF NOT EXISTS teacher_reviews_no_delete
BEFORE DELETE ON teacher_reviews
BEGIN
    SELECT RAISE(ABORT, 'teacher reviews are immutable');
END;
"""

_RUN_COLUMNS = """
run_id, created_at, paper_code, paper_canonical, question_number,
essay_sha256, essay_word_count, essay_character_count, ocr_status,
qp_sha256, ms_sha256, parser_version, source_verification_status,
source_confidence, source_confirmation, strategy_version, prompt_version,
model_version, max_mark, grade_json
"""

_REVIEW_COLUMNS = """
review_id, run_id, sequence, created_at, teacher_mark, reason
"""


class MarkingRunValidationError(ValueError):
    """A caller supplied a marking run that cannot be safely persisted."""


class MarkingRunCorruptError(RuntimeError):
    """Persisted marking data failed strict JSON or invariant validation."""


class TeacherReviewValidationError(ValueError):
    """A teacher review failed strict mark or reason validation."""


@dataclass(frozen=True)
class TeacherReviewRecord:
    review_id: str
    run_id: str
    sequence: int
    created_at: str
    teacher_mark: int
    reason: str


@dataclass(frozen=True)
class MarkingRunRecord:
    run_id: str
    created_at: str
    paper_code: str
    paper_canonical: str
    question_number: str
    essay_sha256: str
    essay_word_count: int
    essay_character_count: int
    grade: EssayGrade
    teacher_reviews: tuple[TeacherReviewRecord, ...]


def _paper_code_text(code: PaperCode) -> str:
    if type(code) is not PaperCode or code.session not in _SESSION_LABELS:
        raise MarkingRunValidationError("paper code is invalid")
    text = (
        f"{code.subject}/{code.paper}{code.variant}/"
        f"{_SESSION_LABELS[code.session]}/{code.year % 100:02d}"
    )
    try:
        parsed = PaperCode.parse(text)
    except ValueError as exc:
        raise MarkingRunValidationError("paper code is invalid") from exc
    if parsed != code:
        raise MarkingRunValidationError("paper code is not canonical")
    return text


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace(
        "+00:00", "Z"
    )


def _is_uuid4(value: object) -> bool:
    try:
        parsed = UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return False
    return parsed.version == 4 and str(parsed) == value


def _is_utc_timestamp(value: object) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(None)


def _canonical_grade(grade: EssayGrade) -> tuple[EssayGrade, str]:
    if type(grade) is not EssayGrade:
        raise MarkingRunValidationError("grade must be an exact EssayGrade")
    try:
        grade_json = grade.model_dump_json(by_alias=True)
        validated = EssayGrade.model_validate_json(grade_json, strict=True)
    except (TypeError, ValueError, ValidationError) as exc:
        raise MarkingRunValidationError("grade failed strict validation") from exc
    if len(grade_json.encode("utf-8")) > MAX_CANONICAL_GRADE_BYTES:
        raise MarkingRunValidationError("canonical grade exceeds 256 KiB")
    return validated, grade_json


def _contains_complete_essay_in_free_text(
    essay_text: str,
    grade: EssayGrade,
) -> bool:
    essay = normalise_private_text(essay_text)
    return bool(essay) and any(
        essay in normalise_private_text(value)
        for value in iter_private_content_strings(grade)
    )


def _validate_grade_invariants(
    *,
    code: PaperCode,
    essay_text: str,
    essay_sha256: str,
    grade: EssayGrade,
) -> None:
    provenance = grade.provenance
    if provenance.paper_canonical != code.canonical:
        raise MarkingRunValidationError("grade paper provenance does not match")
    if provenance.essay_sha256 != essay_sha256:
        raise MarkingRunValidationError("grade essay provenance does not match")
    try:
        question = QuestionNumber.parse(provenance.question_number)
    except ValueError as exc:
        raise MarkingRunValidationError("grade question provenance is invalid") from exc
    uncertain_source = (
        provenance.source_verification_status != "verified"
        or provenance.source_confidence < 0.8
    )
    invariants = (
        question.canonical == provenance.question_number,
        provenance.ocr_status in {"not_applicable", "confirmed"},
        provenance.strategy_version == "economics-essay-v1",
        0 <= grade.final_mark <= grade.max_mark,
        grade.level == grade.rubric.overall.level,
        not uncertain_source
        or (provenance.source_confirmation and grade.needs_review),
    )
    if not all(invariants):
        raise MarkingRunValidationError("grade invariants are invalid")
    if _contains_complete_essay_in_free_text(
        essay_text,
        grade,
    ) or reconstructs_complete_essay(essay_text, grade):
        raise MarkingRunValidationError(
            "canonical grade must not contain the complete essay"
        )


class MarkingRunStore:
    """Store immutable grading recommendations and append-only teacher reviews."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        enabled = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        if enabled != 1:
            connection.close()
            raise sqlite3.OperationalError("SQLite foreign keys are unavailable")
        return connection

    def create(
        self,
        paper_code: PaperCode,
        essay_text: str,
        grade: EssayGrade,
    ) -> MarkingRunRecord:
        if type(essay_text) is not str:
            raise MarkingRunValidationError("essay must be a strict string")
        code_text = _paper_code_text(paper_code)
        validated_grade, grade_json = _canonical_grade(grade)
        essay_sha256 = hashlib_sha256(essay_text)
        _validate_grade_invariants(
            code=paper_code,
            essay_text=essay_text,
            essay_sha256=essay_sha256,
            grade=validated_grade,
        )
        run_id = str(uuid4())
        created_at = _utc_timestamp()
        word_count = len(re.findall(r"\S+", essay_text))
        values = (
            run_id,
            created_at,
            code_text,
            paper_code.canonical,
            validated_grade.provenance.question_number,
            essay_sha256,
            word_count,
            len(essay_text),
            validated_grade.provenance.ocr_status,
            validated_grade.provenance.qp_sha256,
            validated_grade.provenance.ms_sha256,
            validated_grade.provenance.parser_version,
            validated_grade.provenance.source_verification_status,
            validated_grade.provenance.source_confidence,
            int(validated_grade.provenance.source_confirmation),
            validated_grade.provenance.strategy_version,
            validated_grade.provenance.prompt_version,
            validated_grade.provenance.model_version,
            validated_grade.max_mark,
            grade_json,
        )
        placeholders = ",".join("?" for _ in values)
        with closing(self._connect()) as connection:
            with connection:
                connection.execute(
                    f"INSERT INTO marking_runs ({_RUN_COLUMNS}) "
                    f"VALUES ({placeholders})",
                    values,
                )
        return MarkingRunRecord(
            run_id=run_id,
            created_at=created_at,
            paper_code=code_text,
            paper_canonical=paper_code.canonical,
            question_number=validated_grade.provenance.question_number,
            essay_sha256=essay_sha256,
            essay_word_count=word_count,
            essay_character_count=len(essay_text),
            grade=validated_grade,
            teacher_reviews=(),
        )

    def get(self, run_id: str) -> MarkingRunRecord | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT {_RUN_COLUMNS} FROM marking_runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if row is None:
                return None
            review_rows = connection.execute(
                f"SELECT {_REVIEW_COLUMNS} FROM teacher_reviews "
                "WHERE run_id = ? ORDER BY sequence",
                (run_id,),
            ).fetchall()
        return _record_from_row(row, review_rows)

    def append_teacher_review(
        self,
        run_id: str,
        teacher_mark: int,
        reason: str,
        essay_text: str,
    ) -> TeacherReviewRecord | None:
        if type(run_id) is not str or not _is_uuid4(run_id):
            raise TeacherReviewValidationError("run ID must be a UUID4 string")
        if type(teacher_mark) is not int or teacher_mark < 0:
            raise TeacherReviewValidationError(
                "teacher mark must be a non-negative strict integer"
            )
        if type(reason) is not str:
            raise TeacherReviewValidationError("review reason must be a strict string")
        if type(essay_text) is not str:
            raise TeacherReviewValidationError("essay must be a strict string")
        if not MIN_ESSAY_CHARS <= len(essay_text) <= MAX_ESSAY_CHARS:
            raise TeacherReviewValidationError(
                "essay must contain between 20 and 50000 characters"
            )
        normalized_reason = reason.strip()
        if not MIN_REVIEW_REASON_CHARS <= len(normalized_reason) <= MAX_REVIEW_REASON_CHARS:
            raise TeacherReviewValidationError(
                "review reason must contain between 10 and 2000 characters"
            )

        with closing(self._connect()) as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    f"SELECT {_RUN_COLUMNS} FROM marking_runs WHERE run_id = ?",
                    (run_id,),
                ).fetchone()
                if row is None:
                    connection.rollback()
                    return None
                existing_rows = connection.execute(
                    f"SELECT {_REVIEW_COLUMNS} FROM teacher_reviews "
                    "WHERE run_id = ? ORDER BY sequence",
                    (run_id,),
                ).fetchall()
                record = _record_from_row(row, existing_rows)
                if hashlib_sha256(essay_text) != record.essay_sha256:
                    raise TeacherReviewValidationError(
                        "essay does not match the immutable marking run"
                    )
                if teacher_mark > record.grade.max_mark:
                    raise TeacherReviewValidationError(
                        "teacher mark exceeds the run maximum"
                    )
                persisted_free_text = (
                    *iter_private_content_strings(record.grade),
                    *(review.reason for review in record.teacher_reviews),
                    normalized_reason,
                )
                if reconstructs_complete_essay_from_values(
                    essay_text,
                    persisted_free_text,
                ):
                    raise TeacherReviewValidationError(
                        "teacher reviews must not reconstruct the complete essay"
                    )
                sequence = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 "
                    "FROM teacher_reviews WHERE run_id = ?",
                    (run_id,),
                ).fetchone()[0]
                review = TeacherReviewRecord(
                    review_id=str(uuid4()),
                    run_id=run_id,
                    sequence=sequence,
                    created_at=_utc_timestamp(),
                    teacher_mark=teacher_mark,
                    reason=normalized_reason,
                )
                connection.execute(
                    f"INSERT INTO teacher_reviews ({_REVIEW_COLUMNS}) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        review.review_id,
                        review.run_id,
                        review.sequence,
                        review.created_at,
                        review.teacher_mark,
                        review.reason,
                    ),
                )
                connection.commit()
                return review
            except Exception:
                connection.rollback()
                raise


def hashlib_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _record_from_row(
    row: sqlite3.Row,
    review_rows: list[sqlite3.Row] | tuple[sqlite3.Row, ...] = (),
) -> MarkingRunRecord:
    try:
        grade_json = row["grade_json"]
        if type(grade_json) is not str:
            raise ValueError("grade JSON is not text")
        if len(grade_json.encode("utf-8")) > MAX_CANONICAL_GRADE_BYTES:
            raise ValueError("grade JSON exceeds its bound")
        grade = EssayGrade.model_validate_json(grade_json, strict=True)
        if grade.model_dump_json(by_alias=True) != grade_json:
            raise ValueError("grade JSON is not canonical")
        code = PaperCode.parse(row["paper_code"])
        question = QuestionNumber.parse(row["question_number"])
        if not _is_uuid4(row["run_id"]) or not _is_utc_timestamp(row["created_at"]):
            raise ValueError("run identity is invalid")
        if code.canonical != row["paper_canonical"]:
            raise ValueError("paper identifiers disagree")
        if question.canonical != row["question_number"]:
            raise ValueError("question identifier is not canonical")
        provenance = grade.provenance
        invariants = (
            provenance.paper_canonical == row["paper_canonical"],
            provenance.question_number == row["question_number"],
            provenance.essay_sha256 == row["essay_sha256"],
            provenance.qp_sha256 == row["qp_sha256"],
            provenance.ms_sha256 == row["ms_sha256"],
            provenance.parser_version == row["parser_version"],
            provenance.source_verification_status
            == row["source_verification_status"],
            provenance.source_confidence == row["source_confidence"],
            provenance.source_confirmation == bool(row["source_confirmation"]),
            provenance.ocr_status == row["ocr_status"],
            provenance.strategy_version == row["strategy_version"],
            provenance.prompt_version == row["prompt_version"],
            provenance.model_version == row["model_version"],
            grade.max_mark == row["max_mark"],
            provenance.ocr_status in {"not_applicable", "confirmed"},
            provenance.strategy_version == "economics-essay-v1",
            0 <= grade.final_mark <= grade.max_mark,
            grade.level == grade.rubric.overall.level,
            (
                provenance.source_verification_status == "verified"
                and provenance.source_confidence >= 0.8
            )
            or (provenance.source_confirmation and grade.needs_review),
            type(row["essay_word_count"]) is int and row["essay_word_count"] >= 0,
            type(row["essay_character_count"]) is int
            and row["essay_character_count"] >= 0,
            type(row["source_confirmation"]) is int
            and row["source_confirmation"] in (0, 1),
            type(row["essay_sha256"]) is str
            and _SHA256_PATTERN.fullmatch(row["essay_sha256"]) is not None,
        )
        if not all(invariants):
            raise ValueError("stored run invariants disagree")
        reviews = _reviews_from_rows(
            review_rows,
            run_id=row["run_id"],
            max_mark=grade.max_mark,
        )
    except (IndexError, KeyError, TypeError, ValueError, ValidationError) as exc:
        raise MarkingRunCorruptError("stored marking run is corrupt") from exc
    return MarkingRunRecord(
        run_id=row["run_id"],
        created_at=row["created_at"],
        paper_code=row["paper_code"],
        paper_canonical=row["paper_canonical"],
        question_number=row["question_number"],
        essay_sha256=row["essay_sha256"],
        essay_word_count=row["essay_word_count"],
        essay_character_count=row["essay_character_count"],
        grade=grade,
        teacher_reviews=reviews,
    )


def _reviews_from_rows(
    rows: list[sqlite3.Row] | tuple[sqlite3.Row, ...],
    *,
    run_id: str,
    max_mark: int,
) -> tuple[TeacherReviewRecord, ...]:
    reviews: list[TeacherReviewRecord] = []
    for expected_sequence, row in enumerate(rows, start=1):
        review = TeacherReviewRecord(
            review_id=row["review_id"],
            run_id=row["run_id"],
            sequence=row["sequence"],
            created_at=row["created_at"],
            teacher_mark=row["teacher_mark"],
            reason=row["reason"],
        )
        valid = (
            _is_uuid4(review.review_id)
            and review.run_id == run_id
            and type(review.sequence) is int
            and review.sequence == expected_sequence
            and _is_utc_timestamp(review.created_at)
            and type(review.teacher_mark) is int
            and 0 <= review.teacher_mark <= max_mark
            and type(review.reason) is str
            and review.reason == review.reason.strip()
            and MIN_REVIEW_REASON_CHARS
            <= len(review.reason)
            <= MAX_REVIEW_REASON_CHARS
        )
        if not valid:
            raise ValueError("stored teacher review is invalid")
        reviews.append(review)
    return tuple(reviews)


__all__ = [
    "MAX_CANONICAL_GRADE_BYTES",
    "MAX_REVIEW_REASON_CHARS",
    "MIN_REVIEW_REASON_CHARS",
    "MarkingRunCorruptError",
    "MarkingRunRecord",
    "MarkingRunStore",
    "MarkingRunValidationError",
    "TeacherReviewRecord",
    "TeacherReviewValidationError",
]
