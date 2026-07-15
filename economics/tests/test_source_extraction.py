from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
import hashlib
import math
from pathlib import Path

import pymupdf
import pytest

from economics.corpus.extract import (
    PARSER_VERSION,
    extract_generic_mark_scheme_text,
    extract_mark_scheme_blocks,
    extract_mark_scheme_blocks_by_page,
    extract_question_blocks,
    extract_question_blocks_by_page,
)
from economics.corpus.manifest import PaperAsset
from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack


PAPER_CODE = PaperCode.parse("9708/22/M/J/24")
QP_HASH = "1" * 64
MS_HASH = "2" * 64


@pytest.fixture
def mark_scheme_text() -> str:
    fixture = Path(__file__).parent / "fixtures" / "mark_scheme_excerpt.txt"
    return fixture.read_text(encoding="utf-8")


def _source_pack(question: str = "2(a)") -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PAPER_CODE,
        question_number=QuestionNumber.parse(question),
        question_text="Explain a change shown in Table A. [8]",
        max_mark=8,
        qp_pages=(2,),
        ms_pages=(3, 4),
        generic_mark_scheme_text="AO1 knowledge\nAO2 analysis\nLevel 2",
        mark_scheme_text="Indicative content\nA supported explanation.\nGuidance",
        indicative_content="A supported explanation.",
        guidance="Accept any valid response.",
        qp_sha256=QP_HASH,
        ms_sha256=MS_HASH,
        parser_version="economics-source-v1",
        confidence=0.8,
    )


def _write_pdf(path: Path, pages: tuple[str, ...]) -> None:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=10)
    document.save(path)
    document.close()


def test_question_blocks_recognise_split_main_and_subpart_headers():
    text = """2
(a)
Using Table A, explain the invented change. [8]
(b)
Using Table B, assess the fictional policy. [12]
3
Discuss another fictional issue. [20]
"""

    blocks = extract_question_blocks(text)

    assert set(blocks) == {"2(a)", "2(b)", "3"}
    assert "Table A" in blocks["2(a)"]
    assert "Table B" in blocks["2(b)"]
    assert blocks["2(a)"] != blocks["2(b)"]


def test_economics_mark_scheme_blocks_merge_repeated_pages_without_collision(
    mark_scheme_text,
):
    blocks = extract_mark_scheme_blocks(mark_scheme_text)

    assert "2(a)" in blocks
    assert "2(b)" in blocks
    assert "Additional Guidance" in blocks["2(a)"]
    assert "fictional policy" not in blocks["2(a)"]
    assert blocks["2(a)"] != blocks["2(b)"]


def test_special_economics_mark_scheme_markers_are_retained(mark_scheme_text):
    blocks = extract_mark_scheme_blocks(mark_scheme_text)
    combined = "\n".join(blocks.values())
    generic = extract_generic_mark_scheme_text({1: mark_scheme_text})

    assert "Table A" in combined
    assert "Table B" in combined
    assert all(marker in generic for marker in ("AO1", "AO2", "AO3", "Level"))
    assert "Indicative content" in combined
    assert "Guidance" in combined
    assert "Accept any valid response" in combined
    assert "Accept all valid responses" in combined


def test_page_aware_extraction_uses_one_based_pages_and_merges_repeated_blocks():
    question_pages = {
        2: "2\n(a)\nExplain an invented change. [8]",
        3: "2\n(b)\nAssess an invented policy. [12]",
    }
    mark_scheme_pages = {
        5: "2(a)\nIndicative content\nFirst explanation.",
        6: "2(a)\nGuidance\nAccept any valid response.",
    }

    question_blocks = extract_question_blocks_by_page(question_pages)
    mark_blocks = extract_mark_scheme_blocks_by_page(mark_scheme_pages)

    assert question_blocks["2(a)"].pages == (2,)
    assert question_blocks["2(b)"].pages == (3,)
    assert mark_blocks["2(a)"].pages == (5, 6)
    assert "First explanation" in mark_blocks["2(a)"].text
    assert "Accept any valid response" in mark_blocks["2(a)"].text


def test_mark_scheme_ignores_inline_references_and_next_question_page_preamble():
    pages = {
        4: "4(b) is only a generic example reference.",
        5: "2(a)\nIndicative content\nFirst answer block.",
        6: "Running page header\n2(b)\nIndicative content\nSecond answer block.",
    }

    blocks = extract_mark_scheme_blocks_by_page(pages)

    assert set(blocks) == {"2(a)", "2(b)"}
    assert blocks["2(a)"].pages == (5,)
    assert "Running page header" not in blocks["2(a)"].text
    assert blocks["2(b)"].pages == (6,)


def test_source_pack_is_immutable_and_defaults_to_unverified():
    pack = _source_pack()

    assert pack.verification_status == "unverified"
    with pytest.raises(FrozenInstanceError):
        pack.confidence = 1.0  # type: ignore[misc]


@pytest.mark.parametrize(
    "changes",
    (
        {"confidence": -0.01},
        {"confidence": 1.01},
        {"confidence": math.nan},
        {"verification_status": "pending"},
        {"qp_sha256": "not-a-sha256"},
        {"ms_sha256": "A" * 64},
    ),
)
def test_source_pack_rejects_invalid_confidence_status_and_hashes(changes):
    with pytest.raises(ValueError):
        replace(_source_pack(), **changes)


def test_repository_round_trips_exact_source_evidence_and_available_numbers(tmp_path):
    repository = CorpusRepository(tmp_path / "economics.sqlite3")
    first = _source_pack("2(a)")
    second = replace(
        _source_pack("2(b)"),
        question_number=QuestionNumber.parse("2(b)"),
        question_text="Assess the policy shown in Table B. [12]",
        max_mark=12,
        qp_pages=(2, 3),
        ms_pages=(5,),
        confidence=0.7,
        verification_status="verified",
    )

    repository.save(first)
    repository.save(second)

    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("2a")) == first
    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("2(b)")) == second
    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("3")) is None
    assert repository.available_question_numbers(PAPER_CODE) == (
        QuestionNumber.parse("2(a)"),
        QuestionNumber.parse("2(b)"),
    )
    loaded = repository.resolve(PAPER_CODE, QuestionNumber.parse("2(b)"))
    assert loaded is not None
    assert loaded.qp_pages == (2, 3)
    assert loaded.ms_pages == (5,)
    assert loaded.qp_sha256 == QP_HASH
    assert loaded.ms_sha256 == MS_HASH
    assert loaded.parser_version == "economics-source-v1"
    assert loaded.verification_status == "verified"


def test_index_asset_extracts_only_paired_questions_and_persists_provenance(tmp_path):
    qp_path = tmp_path / "9708_s24_qp_22.pdf"
    ms_path = tmp_path / "9708_s24_ms_22.pdf"
    _write_pdf(
        qp_path,
        (
            "2\n(a)\nUsing Table A, explain an invented market change. [8]\n"
            "(b)\nUsing Table B, assess a fictional policy. [12]",
            "3\nDiscuss an unpaired fictional issue. [20]",
        ),
    )
    _write_pdf(
        ms_path,
        (
            "Generic marking guidance\nAO1 Knowledge\nAO2 Analysis\n"
            "AO3 Evaluation\nLevel 3 supported judgement\n"
            "2(a)\nIndicative content\nExplain a plausible chain.\nGuidance\n"
            "Accept any valid response.\n"
            "2(b)\nIndicative content\nAssess both sides.\nGuidance\n"
            "Accept all valid responses.",
            "2(a)\nAdditional Guidance\nCredit another valid explanation.",
        ),
    )
    asset = PaperAsset(
        paper_code=PAPER_CODE,
        qp_path=qp_path,
        ms_path=ms_path,
        qp_sha256=hashlib.sha256(qp_path.read_bytes()).hexdigest(),
        ms_sha256=hashlib.sha256(ms_path.read_bytes()).hexdigest(),
    )
    repository = CorpusRepository(tmp_path / "index.sqlite3")

    packs = repository.index_asset(asset)

    assert tuple(pack.question_number.canonical for pack in packs) == ("2(a)", "2(b)")
    assert tuple(pack.max_mark for pack in packs) == (8, 12)
    assert packs[0].qp_pages == (1,)
    assert packs[0].ms_pages == (1, 2)
    assert packs[0].verification_status == "unverified"
    assert packs[0].parser_version == PARSER_VERSION
    assert packs[0].qp_sha256 == asset.qp_sha256
    assert packs[0].ms_sha256 == asset.ms_sha256
    assert "Additional Guidance" in packs[0].mark_scheme_text
    assert "AO1" in packs[0].generic_mark_scheme_text
    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("3")) is None
