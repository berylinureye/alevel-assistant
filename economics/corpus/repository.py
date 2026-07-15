"""Economics-specific SQLite persistence for exact question source packs."""

from __future__ import annotations

from contextlib import closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from economics.corpus.extract import (
    PARSER_VERSION,
    extract_generic_mark_scheme_text,
    extract_mark_scheme_blocks_by_page,
    extract_mark_scheme_sections,
    extract_max_mark,
    extract_pdf_pages,
    extract_question_blocks_by_page,
)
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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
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

    def index_asset(self, asset: PaperAsset) -> tuple[QuestionSourcePack, ...]:
        """Extract and transactionally replace all complete QP/MS question pairs."""

        if type(asset) is not PaperAsset:
            raise ValueError("asset must be an exact PaperAsset")
        code = _validate_paper_code(asset.paper_code)
        qp_path = Path(asset.qp_path)
        ms_path = Path(asset.ms_path)
        if not qp_path.is_file() or not ms_path.is_file():
            raise FileNotFoundError("both question paper and mark scheme must exist")
        if _sha256(qp_path) != asset.qp_sha256:
            raise ValueError("question paper SHA-256 does not match the manifest")
        if _sha256(ms_path) != asset.ms_sha256:
            raise ValueError("mark scheme SHA-256 does not match the manifest")

        qp_pages = extract_pdf_pages(qp_path)
        ms_pages = extract_pdf_pages(ms_path)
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

        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM economics_question_source_packs "
                    "WHERE paper_canonical = ?",
                    (code.canonical,),
                )
                connection.executemany(_INSERT, map(_pack_values, packs))
        return tuple(packs)
