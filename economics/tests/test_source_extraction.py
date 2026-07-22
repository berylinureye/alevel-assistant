from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
import hashlib
import math
from pathlib import Path

import pymupdf
import pytest

from economics.corpus import repository as repository_module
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
    path.parent.mkdir(parents=True, exist_ok=True)
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=10)
    document.save(path)
    document.close()


def _asset_from_pages(
    root: Path,
    *,
    qp_pages: tuple[str, ...],
    ms_pages: tuple[str, ...],
) -> PaperAsset:
    paper_dir = root / "9708" / "2024"
    qp_path = paper_dir / "9708_s24_qp_22.pdf"
    ms_path = paper_dir / "9708_s24_ms_22.pdf"
    _write_pdf(qp_path, qp_pages)
    _write_pdf(ms_path, ms_pages)
    return PaperAsset(
        paper_code=PAPER_CODE,
        qp_path=qp_path,
        ms_path=ms_path,
        qp_sha256=hashlib.sha256(qp_path.read_bytes()).hexdigest(),
        ms_sha256=hashlib.sha256(ms_path.read_bytes()).hexdigest(),
    )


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


def test_question_blocks_stop_at_the_bracketed_mark_before_page_boilerplate():
    text = """2
(a)
Explain an invented change. [8]
(b)
Assess an invented policy. [12]
OR
Section C
Answer one question.
3
(a)
Explain another invented change. [8]
(b)
Assess another invented policy. [12]
Permission to reproduce third-party material has been sought.
"""

    blocks = extract_question_blocks(text)

    assert blocks["2(b)"] == "(b)\nAssess an invented policy. [12]"
    assert blocks["3(b)"] == "(b)\nAssess another invented policy. [12]"
    assert "OR" not in blocks["2(b)"]
    assert "Permission to reproduce" not in blocks["3(b)"]


def test_question_block_keeps_content_through_its_last_bracketed_mark():
    blocks = extract_question_blocks(
        """6
Discuss the first invented effect. [4]
Then assess the combined outcome using a second argument. [8]
Footer text that is not part of the question.
"""
    )

    assert blocks["6"] == (
        "6\n"
        "Discuss the first invented effect. [4]\n"
        "Then assess the combined outcome using a second argument. [8]"
    )


def test_question_block_pages_exclude_pages_containing_only_trimmed_boilerplate():
    blocks = extract_question_blocks_by_page(
        {
            4: "6\nDiscuss the first invented effect. [4]",
            5: "Then assess the combined outcome. [8]",
            6: "Permission to reproduce third-party material has been sought.",
        }
    )

    assert blocks["6"].pages == (4, 5)
    assert blocks["6"].text.endswith("combined outcome. [8]")
    assert "Permission to reproduce" not in blocks["6"].text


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


def test_generic_mark_scheme_does_not_mix_question_specific_ao_allocations():
    pages = {
        1: (
            "Generic marking tables\n"
            "AO1 rewards knowledge.\n"
            "AO2 rewards analysis.\n"
            "AO3 rewards evaluation.\n"
            "Level descriptors use best fit."
        ),
        2: (
            "2(a)\n"
            "Award up to 3 marks for AO1, up to 3 marks for AO2, "
            "and up to 2 marks for AO3."
        ),
        3: (
            "2(b)\n"
            "AO1 and AO2 out of 8 marks. AO3 out of 4 marks."
        ),
    }

    generic = extract_generic_mark_scheme_text(pages)

    assert "Generic marking tables" in generic
    assert "AO1 rewards knowledge" in generic
    assert "up to 3 marks" not in generic
    assert "AO1 and AO2 out of 8 marks" not in generic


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


def test_paper_4_question_blocks_keep_main_number_across_pages():
    pages = {
        2: (
            "2\n9708/42/F/M/23\nSection A\nAnswer all parts of Question 1.\n"
            "1\nIncreasing public sector debt is a good policy\n"
            "A data-response passage continues on this page."
        ),
        3: (
            "3\n9708/42/F/M/23\n"
            "(a) State what is meant by a recession.\n[3]\n"
            "(b) Analyse why governments borrow.\n[5]\n"
            "Section B\nAnswer one question.\nEITHER\n"
            "2\nThe use of air travel leads to market failure caused by negative externalities.\n"
            "With the help of a diagram, assess government intervention.\n[20]"
        ),
    }

    blocks = extract_question_blocks_by_page(pages)

    assert set(blocks) == {"1(a)", "1(b)", "2"}
    assert blocks["1(a)"].pages == (3,)
    assert "recession" in blocks["1(a)"].text
    assert "air travel" in blocks["2"].text


def test_paper_4_mark_scheme_blocks_accept_standalone_and_repeated_main_headers():
    pages = {
        3: (
            "9708/42\nPage 3 of 15\nSocial Science-Specific Marking Principles\n"
            "1\nComponents using point-based marking:\nGeneric guidance only."
        ),
        9: (
            "9708/42\nPage 9 of 15\nQuestion\nAnswer\nMarks\nEITHER\n"
            "2\nThe use of air travel leads to market failure.\n"
            "Indicative content\nFirst answer block."
        ),
        10: (
            "9708/42\nPage 10 of 15\nQuestion\nAnswer\nMarks\n"
            "2\nAO3 Evaluation\nAdditional Guidance\nSecond answer block.\n"
            "14\nAO3 Evaluation\n6"
        ),
    }

    blocks = extract_mark_scheme_blocks_by_page(pages)

    assert set(blocks) == {"2"}
    assert blocks["2"].pages == (9, 10)
    assert "First answer block" in blocks["2"].text
    assert "Second answer block" in blocks["2"].text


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


def test_repository_reports_current_canonical_asset_hashes(tmp_path):
    corpus_root = tmp_path / "current-assets"
    asset = _asset_from_pages(
        corpus_root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )
    repository = CorpusRepository(
        tmp_path / "current-assets.sqlite3",
        corpus_root=corpus_root,
    )

    hashes = repository.current_asset_hashes(PAPER_CODE)

    assert hashes.qp_sha256 == asset.qp_sha256
    assert hashes.ms_sha256 == asset.ms_sha256
    assert not hasattr(hashes, "qp_bytes")
    assert not hasattr(hashes, "qp_path")


def test_index_asset_extracts_only_paired_questions_and_persists_provenance(tmp_path):
    asset = _asset_from_pages(
        tmp_path,
        qp_pages=(
            "2\n(a)\nUsing Table A, explain an invented market change. [8]\n"
            "(b)\nUsing Table B, assess a fictional policy. [12]",
            "3\nDiscuss an unpaired fictional issue. [20]",
        ),
        ms_pages=(
            "Generic marking guidance\nAO1 Knowledge\nAO2 Analysis\n"
            "AO3 Evaluation\nLevel 3 supported judgement\n"
            "2(a)\nIndicative content\nExplain a plausible chain.\nGuidance\n"
            "Accept any valid response.\n"
            "2(b)\nIndicative content\nAssess both sides.\nGuidance\n"
            "Accept all valid responses.",
            "2(a)\nAdditional Guidance\nCredit another valid explanation.",
        ),
    )
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=tmp_path,
    )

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


@pytest.mark.parametrize("replace_existing", (False, True))
def test_empty_reindex_fails_closed_and_preserves_existing(tmp_path, replace_existing):
    corpus_root = tmp_path / "empty"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=corpus_root,
    )
    existing = _source_pack("2(a)")
    repository.save(existing)
    asset = _asset_from_pages(
        corpus_root,
        qp_pages=("No parseable question header.",),
        ms_pages=("No parseable mark-scheme header.",),
    )

    with pytest.raises(ValueError, match="no complete"):
        repository.index_asset(asset, replace_existing=replace_existing)

    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("2(a)")) == existing


@pytest.mark.parametrize(
    ("replace_existing", "old_question_remains"),
    ((False, True), (True, False)),
)
def test_partial_reindex_requires_explicit_replace_policy(
    tmp_path, replace_existing, old_question_remains
):
    corpus_root = tmp_path / "partial"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=corpus_root,
    )
    old = replace(
        _source_pack("2(b)"),
        question_number=QuestionNumber.parse("2(b)"),
        question_text="An older reviewed question. [12]",
        max_mark=12,
        verification_status="verified",
    )
    repository.save(old)
    asset = _asset_from_pages(
        corpus_root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )

    repository.index_asset(asset, replace_existing=replace_existing)

    loaded = repository.resolve(PAPER_CODE, QuestionNumber.parse("2(b)"))
    assert (loaded is not None) is old_question_remains
    if loaded is not None:
        assert loaded.verification_status == "verified"


@pytest.mark.parametrize("review_status", ("verified", "rejected"))
def test_identical_reindex_preserves_manual_review_status(tmp_path, review_status):
    corpus_root = tmp_path / "stable"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=corpus_root,
    )
    asset = _asset_from_pages(
        corpus_root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )
    first = repository.index_asset(asset)[0]
    repository.save(replace(first, verification_status=review_status))

    returned = repository.index_asset(asset)

    assert returned[0].verification_status == review_status
    loaded = repository.resolve(PAPER_CODE, QuestionNumber.parse("2(a)"))
    assert loaded is not None
    assert loaded.verification_status == review_status


def test_changed_source_resets_manual_review_status(tmp_path):
    root = tmp_path / "changed"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=root,
    )
    asset = _asset_from_pages(
        root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )
    first = repository.index_asset(asset)[0]
    repository.save(replace(first, verification_status="verified"))
    changed_asset = _asset_from_pages(
        root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=(
            "2(a)\nIndicative content\nExplain a valid chain and a counterpoint.",
        ),
    )

    returned = repository.index_asset(changed_asset)

    assert returned[0].verification_status == "unverified"


def test_changed_parser_evidence_resets_manual_review_status(tmp_path, monkeypatch):
    root = tmp_path / "parser-change"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=root,
    )
    asset = _asset_from_pages(
        root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )
    first = repository.index_asset(asset)[0]
    repository.save(replace(first, verification_status="verified"))
    next_parser_version = f"{PARSER_VERSION}-changed"
    monkeypatch.setattr(repository_module, "PARSER_VERSION", next_parser_version)

    returned = repository.index_asset(asset)

    assert returned[0].parser_version == next_parser_version
    assert returned[0].verification_status == "unverified"


def test_reindex_policy_must_be_boolean_and_does_not_mutate(tmp_path):
    corpus_root = tmp_path / "policy"
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=corpus_root,
    )
    existing = _source_pack("2(a)")
    repository.save(existing)
    asset = _asset_from_pages(
        corpus_root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nExplain a valid chain.",),
    )

    with pytest.raises(ValueError, match="replace_existing"):
        repository.index_asset(asset, replace_existing="yes")  # type: ignore[arg-type]

    assert repository.resolve(PAPER_CODE, QuestionNumber.parse("2(a)")) == existing


def test_index_asset_rejects_noncanonical_external_paths(tmp_path):
    qp_path = tmp_path / "9708_s24_qp_22.pdf"
    ms_path = tmp_path / "9708_s24_ms_22.pdf"
    _write_pdf(qp_path, ("2\n(a)\nExplain an invented change. [8]",))
    _write_pdf(ms_path, ("2(a)\nIndicative content\nA valid chain.",))
    asset = PaperAsset(
        paper_code=PAPER_CODE,
        qp_path=qp_path,
        ms_path=ms_path,
        qp_sha256=hashlib.sha256(qp_path.read_bytes()).hexdigest(),
        ms_sha256=hashlib.sha256(ms_path.read_bytes()).hexdigest(),
    )
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=tmp_path / "approved-corpus",
    )

    with pytest.raises(ValueError, match="canonical"):
        repository.index_asset(asset)


def test_index_asset_rejects_canonical_paths_outside_configured_root(tmp_path):
    external_root = tmp_path / "external-corpus"
    asset = _asset_from_pages(
        external_root,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nA valid chain.",),
    )
    repository = CorpusRepository(
        tmp_path / "index.sqlite3",
        corpus_root=tmp_path / "approved-corpus",
    )

    with pytest.raises(ValueError, match="configured canonical corpus root"):
        repository.index_asset(asset)


def test_index_asset_rejects_symlinked_asset_before_open(tmp_path):
    external = tmp_path / "external"
    external_qp = external / "qp.pdf"
    external_ms = external / "ms.pdf"
    _write_pdf(external_qp, ("2\n(a)\nExplain an invented change. [8]",))
    _write_pdf(external_ms, ("2(a)\nIndicative content\nA valid chain.",))
    paper_dir = tmp_path / "corpus" / "9708" / "2024"
    paper_dir.mkdir(parents=True)
    qp_path = paper_dir / "9708_s24_qp_22.pdf"
    ms_path = paper_dir / "9708_s24_ms_22.pdf"
    try:
        qp_path.symlink_to(external_qp)
        ms_path.symlink_to(external_ms)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    asset = PaperAsset(
        paper_code=PAPER_CODE,
        qp_path=qp_path,
        ms_path=ms_path,
        qp_sha256=hashlib.sha256(external_qp.read_bytes()).hexdigest(),
        ms_sha256=hashlib.sha256(external_ms.read_bytes()).hexdigest(),
    )

    with pytest.raises(ValueError, match="unsafe|symlink"):
        CorpusRepository(
            tmp_path / "index.sqlite3",
            corpus_root=tmp_path / "corpus",
        ).index_asset(asset)


def test_index_asset_rejects_symlinked_canonical_directory(tmp_path):
    external_subject = tmp_path / "external-subject"
    asset = _asset_from_pages(
        external_subject.parent,
        qp_pages=("2\n(a)\nExplain an invented change. [8]",),
        ms_pages=("2(a)\nIndicative content\nA valid chain.",),
    )
    real_subject = asset.qp_path.parent.parent
    link_root = tmp_path / "linked-corpus"
    link_root.mkdir()
    linked_subject = link_root / "9708"
    try:
        linked_subject.symlink_to(real_subject, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    linked_qp = linked_subject / "2024" / "9708_s24_qp_22.pdf"
    linked_ms = linked_subject / "2024" / "9708_s24_ms_22.pdf"
    linked_asset = replace(asset, qp_path=linked_qp, ms_path=linked_ms)

    with pytest.raises(ValueError, match="unsafe|symlink"):
        CorpusRepository(
            tmp_path / "index.sqlite3",
            corpus_root=link_root,
        ).index_asset(linked_asset)
