from __future__ import annotations

from dataclasses import replace
import json
import sqlite3

from economics.corpus.audit import audit_corpus, main
from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack


PDF_BYTES = b"%PDF-1.7\nfixture\n%%EOF\n"
PAPER_CODE = PaperCode.parse("9708/22/M/J/24")


def _write_asset(root, filename: str) -> None:
    directory = root / "9708" / "2024"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(PDF_BYTES)


def _pack(question: str, *, status: str = "unverified") -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PAPER_CODE,
        question_number=QuestionNumber.parse(question),
        question_text=f"{question} Explain an invented economic issue. [8]",
        max_mark=8,
        qp_pages=(4,),
        ms_pages=(10,),
        generic_mark_scheme_text="AO1 AO2 AO3 best-fit guidance",
        mark_scheme_text="Award up to 3 marks for AO1.",
        indicative_content="",
        guidance="",
        qp_sha256="1" * 64,
        ms_sha256="2" * 64,
        parser_version="economics-source-test",
        confidence=0.95,
        verification_status=status,
    )


def test_audit_reports_only_local_assets_and_index_quality(tmp_path):
    corpus_root = tmp_path / "papers"
    _write_asset(corpus_root, "9708_s24_qp_22.pdf")
    _write_asset(corpus_root, "9708_s24_ms_22.pdf")
    _write_asset(corpus_root, "9708_w24_qp_21.pdf")
    db_path = tmp_path / "sources.sqlite3"
    repository = CorpusRepository(db_path, corpus_root=corpus_root)
    repository.save(_pack("2(a)", status="verified"))
    repository.save(_pack("2(b)"))

    report = audit_corpus(corpus_root=corpus_root, db_path=db_path)

    assert report.local_candidate_count == 2
    assert report.valid_pdf_count == 3
    assert report.question_paper_count == 2
    assert report.mark_scheme_count == 1
    assert report.qp_ms_pair_count == 1
    assert report.missing_assets == (("9708_w24_21", "ms"),)
    assert report.source_pack_count == 2
    assert report.indexed_pair_count == 1
    assert report.extraction_pair_coverage == 1.0
    assert report.packs_with_max_mark_count == 2
    assert report.verified_source_pack_count == 1
    assert report.unverified_source_pack_count == 1
    assert report.rejected_source_pack_count == 0
    assert report.duplicate_full_question_ids == ()
    assert report.checksum_conflicts == ()


def test_audit_flags_conflicting_pack_hashes_without_touching_network(tmp_path):
    corpus_root = tmp_path / "papers"
    _write_asset(corpus_root, "9708_s24_qp_22.pdf")
    _write_asset(corpus_root, "9708_s24_ms_22.pdf")
    db_path = tmp_path / "sources.sqlite3"
    repository = CorpusRepository(db_path, corpus_root=corpus_root)
    repository.save(_pack("2(a)"))
    repository.save(
        replace(
            _pack("2(b)"),
            qp_sha256="3" * 64,
            ms_sha256="4" * 64,
        )
    )

    report = audit_corpus(corpus_root=corpus_root, db_path=db_path)

    assert report.checksum_conflicts == ("9708_s24_22",)


def test_audit_detects_duplicate_full_question_identifiers_in_corrupt_index(tmp_path):
    corpus_root = tmp_path / "papers"
    corpus_root.mkdir()
    db_path = tmp_path / "sources.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "CREATE TABLE economics_question_source_packs ("
            "paper_canonical TEXT, question_canonical TEXT, question_text TEXT, "
            "max_mark INTEGER, mark_scheme_text TEXT, qp_sha256 TEXT, "
            "ms_sha256 TEXT, verification_status TEXT)"
        )
        row = (
            "9708_s24_22",
            "2(a)",
            "Question",
            8,
            "Mark scheme",
            "1" * 64,
            "2" * 64,
            "unverified",
        )
        connection.executemany(
            "INSERT INTO economics_question_source_packs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (row, row),
        )

    report = audit_corpus(corpus_root=corpus_root, db_path=db_path)

    assert report.duplicate_full_question_ids == ("9708_s24_22:2(a)",)
    assert report.source_pack_count == 2


def test_audit_missing_index_is_read_only_and_does_not_create_a_database(tmp_path):
    db_path = tmp_path / "missing.sqlite3"

    report = audit_corpus(corpus_root=tmp_path / "missing-papers", db_path=db_path)

    assert report.valid_pdf_count == 0
    assert report.qp_ms_pair_count == 0
    assert report.source_pack_count == 0
    assert report.extraction_pair_coverage == 0.0
    assert not db_path.exists()


def test_audit_cli_emits_machine_readable_json_for_explicit_local_paths(
    tmp_path, capsys
):
    exit_code = main(
        [
            "--corpus-root",
            str(tmp_path / "papers"),
            "--db-path",
            str(tmp_path / "missing.sqlite3"),
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert payload["local_candidate_count"] == 0
    assert payload["index_status"] == "missing"
