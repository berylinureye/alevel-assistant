"""Economics-specific SQLite persistence for exact question source packs."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat

from economics.corpus.extract import (
    PARSER_VERSION,
    extract_generic_mark_scheme_text,
    extract_mark_scheme_blocks_by_page,
    extract_mark_scheme_sections,
    extract_max_mark,
    extract_pdf_pages_from_bytes,
    extract_question_blocks_by_page,
)
from economics.corpus.config import DEFAULT_DOWNLOAD_ROOT
from economics.corpus.manifest import PaperAsset
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack


_SCHEMA = """
CREATE TABLE IF NOT EXISTS economics_question_source_packs (
    paper_canonical TEXT NOT NULL,
    question_canonical TEXT NOT NULL,
    subject TEXT NOT NULL,
    year INTEGER NOT NULL,
    session TEXT NOT NULL,
    paper INTEGER NOT NULL,
    variant INTEGER NOT NULL,
    question_text TEXT NOT NULL,
    max_mark INTEGER,
    qp_pages_json TEXT NOT NULL,
    ms_pages_json TEXT NOT NULL,
    generic_mark_scheme_text TEXT NOT NULL,
    mark_scheme_text TEXT NOT NULL,
    indicative_content TEXT NOT NULL,
    guidance TEXT NOT NULL,
    qp_sha256 TEXT NOT NULL,
    ms_sha256 TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL
        CHECK (verification_status IN ('unverified', 'verified', 'rejected')),
    PRIMARY KEY (paper_canonical, question_canonical),
    CHECK (max_mark IS NULL OR max_mark > 0)
)
"""

_INSERT = """
INSERT INTO economics_question_source_packs (
    paper_canonical, question_canonical, subject, year, session, paper, variant,
    question_text, max_mark, qp_pages_json, ms_pages_json,
    generic_mark_scheme_text, mark_scheme_text, indicative_content, guidance,
    qp_sha256, ms_sha256, parser_version, confidence, verification_status
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (paper_canonical, question_canonical) DO UPDATE SET
    subject = excluded.subject,
    year = excluded.year,
    session = excluded.session,
    paper = excluded.paper,
    variant = excluded.variant,
    question_text = excluded.question_text,
    max_mark = excluded.max_mark,
    qp_pages_json = excluded.qp_pages_json,
    ms_pages_json = excluded.ms_pages_json,
    generic_mark_scheme_text = excluded.generic_mark_scheme_text,
    mark_scheme_text = excluded.mark_scheme_text,
    indicative_content = excluded.indicative_content,
    guidance = excluded.guidance,
    qp_sha256 = excluded.qp_sha256,
    ms_sha256 = excluded.ms_sha256,
    parser_version = excluded.parser_version,
    confidence = excluded.confidence,
    verification_status = excluded.verification_status
"""

_SELECT_COLUMNS = """
paper_canonical, question_canonical, subject, year, session, paper, variant,
question_text, max_mark, qp_pages_json, ms_pages_json,
generic_mark_scheme_text, mark_scheme_text, indicative_content, guidance,
qp_sha256, ms_sha256, parser_version, confidence, verification_status
"""

_MAX_PDF_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class CurrentAssetHashes:
    """Current digests from secure canonical QP/MS byte snapshots."""

    qp_sha256: str
    ms_sha256: str


def _validate_paper_code(paper_code: PaperCode) -> PaperCode:
    if type(paper_code) is not PaperCode:
        raise ValueError("paper_code must be an exact PaperCode")
    if (
        paper_code.subject != "9708"
        or type(paper_code.year) is not int
        or not 2000 <= paper_code.year <= 2099
        or paper_code.session not in {"m", "s", "w"}
        or type(paper_code.paper) is not int
        or not 1 <= paper_code.paper <= 9
        or type(paper_code.variant) is not int
        or not 1 <= paper_code.variant <= 9
    ):
        raise ValueError("paper_code is not a valid Cambridge 9708 identifier")
    return paper_code


def _validate_question_number(question_number: QuestionNumber) -> QuestionNumber:
    if type(question_number) is not QuestionNumber:
        raise ValueError("question_number must be an exact QuestionNumber")
    try:
        canonical = QuestionNumber.parse(question_number.canonical)
    except ValueError as exc:
        raise ValueError("question_number is invalid") from exc
    if canonical != question_number:
        raise ValueError("question_number must use its canonical form")
    return question_number


def _validated_pack(pack: QuestionSourcePack) -> QuestionSourcePack:
    if type(pack) is not QuestionSourcePack:
        raise ValueError("pack must be an exact QuestionSourcePack")
    return replace(pack)


def _pack_values(pack: QuestionSourcePack) -> tuple[object, ...]:
    code = pack.paper_code
    return (
        code.canonical,
        pack.question_number.canonical,
        code.subject,
        code.year,
        code.session,
        code.paper,
        code.variant,
        pack.question_text,
        pack.max_mark,
        json.dumps(pack.qp_pages, separators=(",", ":")),
        json.dumps(pack.ms_pages, separators=(",", ":")),
        pack.generic_mark_scheme_text,
        pack.mark_scheme_text,
        pack.indicative_content,
        pack.guidance,
        pack.qp_sha256,
        pack.ms_sha256,
        pack.parser_version,
        pack.confidence,
        pack.verification_status,
    )


def _pack_from_row(row: sqlite3.Row) -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PaperCode(
            subject=row["subject"],
            year=row["year"],
            session=row["session"],
            paper=row["paper"],
            variant=row["variant"],
        ),
        question_number=QuestionNumber.parse(row["question_canonical"]),
        question_text=row["question_text"],
        max_mark=row["max_mark"],
        qp_pages=tuple(json.loads(row["qp_pages_json"])),
        ms_pages=tuple(json.loads(row["ms_pages_json"])),
        generic_mark_scheme_text=row["generic_mark_scheme_text"],
        mark_scheme_text=row["mark_scheme_text"],
        indicative_content=row["indicative_content"],
        guidance=row["guidance"],
        qp_sha256=row["qp_sha256"],
        ms_sha256=row["ms_sha256"],
        parser_version=row["parser_version"],
        confidence=row["confidence"],
        verification_status=row["verification_status"],
    )


def _is_real_directory(path: Path) -> bool:
    try:
        metadata = path.lstat()
        reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        attributes = getattr(metadata, "st_file_attributes", 0)
        return stat.S_ISDIR(metadata.st_mode) and not attributes & reparse_point
    except OSError:
        return False


def _read_windows_snapshot(path: Path) -> bytes:
    """Read a regular non-reparse file from its handle on Windows."""

    try:
        before = path.lstat()
        reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        attributes = getattr(before, "st_file_attributes", 0)
        if not stat.S_ISREG(before.st_mode) or attributes & reparse_point:
            raise ValueError("unsafe non-regular corpus asset")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        file_fd = os.open(path, flags)
        try:
            opened = os.fstat(file_fd)
            if not stat.S_ISREG(opened.st_mode):
                raise ValueError("unsafe non-regular corpus asset")
            if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
                raise ValueError("corpus asset changed while opening")
            with os.fdopen(file_fd, "rb", closefd=True) as handle:
                file_fd = -1
                return handle.read(_MAX_PDF_BYTES + 1)
        finally:
            if file_fd >= 0:
                os.close(file_fd)
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError("unsafe, missing, or symlinked corpus asset") from exc


def _canonical_asset_layout(
    asset: PaperAsset,
    configured_root: Path,
) -> tuple[Path, Path, Path]:
    code = _validate_paper_code(asset.paper_code)
    qp_path = Path(os.path.abspath(os.fspath(asset.qp_path)))
    ms_path = Path(os.path.abspath(os.fspath(asset.ms_path)))
    expected_qp_name = (
        f"{code.subject}_{code.session}{code.year % 100:02d}_"
        f"qp_{code.paper}{code.variant}.pdf"
    )
    expected_ms_name = (
        f"{code.subject}_{code.session}{code.year % 100:02d}_"
        f"ms_{code.paper}{code.variant}.pdf"
    )
    if qp_path.parent != ms_path.parent:
        raise ValueError("QP and MS must share one canonical corpus directory")
    if (
        qp_path.name != expected_qp_name
        or ms_path.name != expected_ms_name
        or qp_path.parent.name != str(code.year)
        or qp_path.parent.parent.name != code.subject
    ):
        raise ValueError("QP/MS paths do not match the canonical corpus layout")
    corpus_root = qp_path.parents[2]
    allowed_root = Path(os.path.abspath(os.fspath(configured_root)))
    if corpus_root != allowed_root:
        raise ValueError("QP/MS paths are outside the configured canonical corpus root")
    expected_directory = corpus_root / code.subject / str(code.year)
    if qp_path.parent != expected_directory:
        raise ValueError("QP/MS paths do not match the canonical corpus layout")
    return corpus_root, qp_path, ms_path


def _read_nofollow_snapshot(
    corpus_root: Path,
    *,
    year: int,
    filename: str,
) -> bytes:
    """Read one bounded file through canonical no-follow directory handles."""

    subject_path = corpus_root / "9708"
    year_path = subject_path / str(year)
    if not all(
        _is_real_directory(path)
        for path in (corpus_root, subject_path, year_path)
    ):
        raise ValueError("unsafe or symlinked corpus directory")
    if (
        not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
        or os.open not in os.supports_dir_fd
    ):
        if os.name != "nt":
            raise RuntimeError("secure no-follow corpus access is unavailable")
        snapshot = _read_windows_snapshot(year_path / filename)
        if len(snapshot) > _MAX_PDF_BYTES:
            raise ValueError("corpus PDF exceeds the maximum supported size")
        if not snapshot.startswith(b"%PDF-"):
            raise ValueError("corpus asset is not a PDF")
        return snapshot

    directory_flags = (
        os.O_RDONLY
        | os.O_DIRECTORY
        | os.O_NOFOLLOW
        | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    directory_fds: list[int] = []
    file_fd: int | None = None
    try:
        root_fd = os.open(corpus_root, directory_flags)
        directory_fds.append(root_fd)
        subject_fd = os.open("9708", directory_flags, dir_fd=root_fd)
        directory_fds.append(subject_fd)
        year_fd = os.open(str(year), directory_flags, dir_fd=subject_fd)
        directory_fds.append(year_fd)
        file_fd = os.open(filename, file_flags, dir_fd=year_fd)
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            raise ValueError("unsafe non-regular corpus asset")
        with os.fdopen(file_fd, "rb", closefd=True) as handle:
            file_fd = None
            snapshot = handle.read(_MAX_PDF_BYTES + 1)
    except ValueError:
        raise
    except OSError as exc:
        raise ValueError("unsafe, missing, or symlinked corpus asset") from exc
    finally:
        if file_fd is not None:
            os.close(file_fd)
        for directory_fd in reversed(directory_fds):
            os.close(directory_fd)

    if len(snapshot) > _MAX_PDF_BYTES:
        raise ValueError("corpus PDF exceeds the maximum supported size")
    if not snapshot.startswith(b"%PDF-"):
        raise ValueError("corpus asset is not a PDF")
    return snapshot


def _asset_snapshots(
    asset: PaperAsset,
    configured_root: Path,
) -> tuple[bytes, bytes]:
    corpus_root, qp_path, ms_path = _canonical_asset_layout(
        asset,
        configured_root,
    )
    qp_snapshot = _read_nofollow_snapshot(
        corpus_root,
        year=asset.paper_code.year,
        filename=qp_path.name,
    )
    ms_snapshot = _read_nofollow_snapshot(
        corpus_root,
        year=asset.paper_code.year,
        filename=ms_path.name,
    )
    if hashlib.sha256(qp_snapshot).hexdigest() != asset.qp_sha256:
        raise ValueError("question paper SHA-256 does not match the manifest")
    if hashlib.sha256(ms_snapshot).hexdigest() != asset.ms_sha256:
        raise ValueError("mark scheme SHA-256 does not match the manifest")
    return qp_snapshot, ms_snapshot


def _same_reviewed_evidence(
    existing: QuestionSourcePack,
    extracted: QuestionSourcePack,
) -> bool:
    return replace(existing, verification_status="unverified") == replace(
        extracted,
        verification_status="unverified",
    )


def _question_sort_key(question: QuestionNumber) -> tuple[int, str]:
    match = re.fullmatch(
        r"(?P<number>[1-9][0-9]*)(?:\((?P<part>[a-z])\))?",
        question.canonical,
    )
    if match is None:
        return (10**9, question.canonical)
    return (int(match.group("number")), match.group("part") or "")


class CorpusRepository:
    """Persist and exactly resolve Economics source packs in one SQLite file."""

    def __init__(
        self,
        db_path: Path,
        *,
        corpus_root: Path = DEFAULT_DOWNLOAD_ROOT,
    ) -> None:
        self.db_path = Path(db_path)
        self.corpus_root = Path(os.path.abspath(os.fspath(corpus_root)))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute(_SCHEMA)
            connection.commit()

    def save(self, pack: QuestionSourcePack) -> None:
        """Atomically insert or replace one exact paper/question source pack."""

        validated = _validated_pack(pack)
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.execute(_INSERT, _pack_values(validated))
            connection.commit()

    def resolve(
        self,
        paper_code: PaperCode,
        question_number: QuestionNumber,
    ) -> QuestionSourcePack | None:
        """Resolve only an exact canonical paper and full question number."""

        code = _validate_paper_code(paper_code)
        number = _validate_question_number(question_number)
        query = (
            f"SELECT {_SELECT_COLUMNS} "
            "FROM economics_question_source_packs "
            "WHERE paper_canonical = ? AND question_canonical = ?"
        )
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                query,
                (code.canonical, number.canonical),
            ).fetchone()
        return None if row is None else _pack_from_row(row)

    def available_question_numbers(
        self,
        paper_code: PaperCode,
    ) -> tuple[QuestionNumber, ...]:
        """Return naturally ordered full question identifiers for one paper."""

        code = _validate_paper_code(paper_code)
        with closing(sqlite3.connect(self.db_path)) as connection:
            rows = connection.execute(
                "SELECT question_canonical "
                "FROM economics_question_source_packs "
                "WHERE paper_canonical = ?",
                (code.canonical,),
            ).fetchall()
        numbers = tuple(QuestionNumber.parse(row[0]) for row in rows)
        return tuple(sorted(numbers, key=_question_sort_key))

    def current_asset_hashes(
        self,
        paper_code: PaperCode,
    ) -> CurrentAssetHashes:
        """Hash secure, bounded snapshots of one canonical local QP/MS pair."""

        code = _validate_paper_code(paper_code)
        filename_prefix = f"{code.subject}_{code.session}{code.year % 100:02d}"
        suffix = f"{code.paper}{code.variant}.pdf"
        qp_snapshot = _read_nofollow_snapshot(
            self.corpus_root,
            year=code.year,
            filename=f"{filename_prefix}_qp_{suffix}",
        )
        ms_snapshot = _read_nofollow_snapshot(
            self.corpus_root,
            year=code.year,
            filename=f"{filename_prefix}_ms_{suffix}",
        )
        return CurrentAssetHashes(
            qp_sha256=hashlib.sha256(qp_snapshot).hexdigest(),
            ms_sha256=hashlib.sha256(ms_snapshot).hexdigest(),
        )

    def index_asset(
        self,
        asset: PaperAsset,
        *,
        replace_existing: bool = False,
    ) -> tuple[QuestionSourcePack, ...]:
        """Safely merge extracted QP/MS pairs into the exact paper index."""

        if type(replace_existing) is not bool:
            raise ValueError("replace_existing must be a boolean")
        if type(asset) is not PaperAsset:
            raise ValueError("asset must be an exact PaperAsset")
        code = _validate_paper_code(asset.paper_code)
        qp_snapshot, ms_snapshot = _asset_snapshots(asset, self.corpus_root)
        qp_pages = extract_pdf_pages_from_bytes(qp_snapshot)
        ms_pages = extract_pdf_pages_from_bytes(ms_snapshot)
        question_blocks = extract_question_blocks_by_page(qp_pages)
        mark_scheme_blocks = extract_mark_scheme_blocks_by_page(ms_pages)
        generic_text = extract_generic_mark_scheme_text(ms_pages)

        complete_numbers = sorted(
            set(question_blocks).intersection(mark_scheme_blocks),
            key=lambda canonical: _question_sort_key(
                QuestionNumber.parse(canonical)
            ),
        )
        packs: list[QuestionSourcePack] = []
        for canonical in complete_numbers:
            question_block = question_blocks[canonical]
            mark_scheme_block = mark_scheme_blocks[canonical]
            indicative_content, guidance = extract_mark_scheme_sections(
                mark_scheme_block.text
            )
            max_mark = extract_max_mark(
                question_block.text,
                mark_scheme_block.text,
            )
            confidence = 0.95 if max_mark is not None else 0.75
            packs.append(
                QuestionSourcePack(
                    paper_code=code,
                    question_number=QuestionNumber.parse(canonical),
                    question_text=question_block.text,
                    max_mark=max_mark,
                    qp_pages=question_block.pages,
                    ms_pages=mark_scheme_block.pages,
                    generic_mark_scheme_text=generic_text,
                    mark_scheme_text=mark_scheme_block.text,
                    indicative_content=indicative_content,
                    guidance=guidance,
                    qp_sha256=asset.qp_sha256,
                    ms_sha256=asset.ms_sha256,
                    parser_version=PARSER_VERSION,
                    confidence=confidence,
                )
            )

        if not packs:
            raise ValueError(
                "no complete QP/MS question pairs extracted; index unchanged"
            )

        persisted: list[QuestionSourcePack] = []
        with closing(sqlite3.connect(self.db_path)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                existing_rows = connection.execute(
                    f"SELECT {_SELECT_COLUMNS} "
                    "FROM economics_question_source_packs "
                    "WHERE paper_canonical = ?",
                    (code.canonical,),
                ).fetchall()
                existing_by_question = {
                    row["question_canonical"]: _pack_from_row(row)
                    for row in existing_rows
                }
                for pack in packs:
                    existing = existing_by_question.get(
                        pack.question_number.canonical
                    )
                    stored = pack
                    if existing is not None and _same_reviewed_evidence(
                        existing,
                        pack,
                    ):
                        stored = replace(
                            pack,
                            verification_status=existing.verification_status,
                        )
                    connection.execute(_INSERT, _pack_values(stored))
                    persisted.append(stored)

                if replace_existing:
                    question_numbers = tuple(
                        pack.question_number.canonical for pack in packs
                    )
                    placeholders = ",".join("?" for _ in question_numbers)
                    connection.execute(
                        "DELETE FROM economics_question_source_packs "
                        "WHERE paper_canonical = ? "
                        f"AND question_canonical NOT IN ({placeholders})",
                        (code.canonical, *question_numbers),
                    )
        return tuple(persisted)
