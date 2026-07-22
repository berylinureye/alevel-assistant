from __future__ import annotations

import hashlib
import importlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

from economics.api.app import create_app
from economics.api.routes import _source_fingerprint
from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode
from economics.domain.papers import QuestionNumber
from economics.domain.sources import QuestionSourcePack
from economics.grading.models import (
    AOJudgement,
    EssayGrade,
    EvidenceOutput,
    GradeProvenance,
    OverallJudgement,
    ReviewOutput,
    RubricOutput,
)
from economics.grading.service import GradingInputError, GradingModelOutputError
from economics.persistence import (
    MarkingRunCorruptError,
    MarkingRunStore,
    MarkingRunValidationError,
    TeacherReviewValidationError,
)


app_module = importlib.import_module("economics.api.app")


PAPER_CODE = PaperCode.parse("9708/22/M/J/24")
ESSAY = (
    "A tax raises firms' costs, so supply falls and the market price rises. "
    "However, if demand is inelastic, consumption may fall only slightly. "
    "Overall, welfare improves only if the external benefit exceeds the loss."
)
QP_HASH = hashlib.sha256(b"question paper").hexdigest()
MS_HASH = hashlib.sha256(b"mark scheme").hexdigest()
QP_BYTES = b"%PDF-QP fixture"
MS_BYTES = b"%PDF-MS fixture"


def _grade() -> EssayGrade:
    evidence = EvidenceOutput(
        claims=("A tax can change welfare.",),
        analysis_chains=("Higher costs reduce supply and raise price.",),
        contextual_application=("The response applies analysis to an indirect tax.",),
        evaluation=("Demand elasticity limits the effect.",),
        judgement=("The conclusion is conditional.",),
        diagram_references=(),
        student_quotes=("A tax raises firms' costs",),
    )
    rubric = RubricOutput(
        ao_judgements=(
            AOJudgement(
                ao="AO1+AO2",
                mark=6,
                max_mark=8,
                level="L3",
                rationale="Accurate knowledge supports a developed causal chain.",
                student_evidence_quotes=("A tax raises firms' costs",),
                rubric_references=("AO1 and AO2 are assessed jointly out of 8",),
            ),
            AOJudgement(
                ao="AO3",
                mark=2,
                max_mark=4,
                level="L2",
                rationale="The response offers a supported condition.",
                student_evidence_quotes=("if demand is inelastic",),
                rubric_references=("AO3 is assessed out of 4",),
            ),
        ),
        overall=OverallJudgement(awarded=8, max_mark=12, level="L3"),
        strengths=("Clear causal analysis.",),
        limiting_factors=("Application could be more precise.",),
        improvement_actions=("Develop the final welfare comparison.",),
    )
    review = ReviewOutput(is_consistent=True, issues=(), confidence="high")
    return EssayGrade(
        evidence=evidence,
        rubric=rubric,
        review=review,
        final_mark=8,
        max_mark=12,
        level="L3",
        needs_review=False,
        confidence="high",
        consistency_issues=(),
        provenance=GradeProvenance(
            paper_canonical=PAPER_CODE.canonical,
            question_number="2(b)",
            qp_sha256=QP_HASH,
            ms_sha256=MS_HASH,
            parser_version="economics-source-v3",
            source_verification_status="verified",
            source_confidence=0.96,
            source_confirmation=False,
            ocr_status="not_applicable",
            strategy_version="economics-essay-v1",
            prompt_version="economics-evidence-first-v1",
            model_version="fake-economics-grader-v1",
            essay_sha256=hashlib.sha256(ESSAY.encode("utf-8")).hexdigest(),
        ),
    )


def _store(tmp_path: Path) -> MarkingRunStore:
    return MarkingRunStore(tmp_path / "marking-runs.db")


def test_store_round_trips_one_canonical_grade_without_full_essay(tmp_path):
    store = _store(tmp_path)

    created = store.create(PAPER_CODE, ESSAY, _grade())
    loaded = store.get(created.run_id)

    assert loaded == created
    assert created.paper_code == "9708/22/M/J/24"
    assert created.paper_canonical == "9708_s24_22"
    assert created.question_number == "2(b)"
    assert created.essay_sha256 == hashlib.sha256(ESSAY.encode("utf-8")).hexdigest()
    assert created.essay_character_count == len(ESSAY)
    assert created.essay_word_count == len(ESSAY.split())
    assert created.grade == _grade()
    assert created.teacher_reviews == ()

    with sqlite3.connect(store.db_path) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(marking_runs)")
        }
        row = connection.execute(
            "SELECT grade_json, essay_sha256 FROM marking_runs WHERE run_id = ?",
            (created.run_id,),
        ).fetchone()
    assert row is not None
    assert "essay_text" not in columns
    assert [name for name in columns if name.endswith("_json")] == ["grade_json"]
    assert ESSAY not in row[0]
    assert "A tax raises firms' costs" in row[0]
    assert row[1] == created.essay_sha256


def test_store_counts_unicode_nonwhitespace_runs_and_exact_characters(tmp_path):
    essay = "税收\u00a0raises\tcosts\n但 welfare improves conditionally."
    base = _grade()
    grade = base.model_copy(
        update={
            "provenance": base.provenance.model_copy(
                update={
                    "essay_sha256": hashlib.sha256(essay.encode("utf-8")).hexdigest()
                }
            )
        }
    )

    created = _store(tmp_path).create(PAPER_CODE, essay, grade)

    assert created.essay_word_count == 7
    assert created.essay_character_count == len(essay)


def test_teacher_reviews_append_in_sequence_without_mutating_the_grade(tmp_path):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())

    first = store.append_teacher_review(
        run.run_id,
        9,
        "  Best-fit judgement after checking evaluation depth.  ",
        ESSAY,
    )
    second = store.append_teacher_review(
        run.run_id,
        8,
        "The original recommendation is also defensible.",
        ESSAY,
    )
    loaded = store.get(run.run_id)

    assert first is not None and second is not None and loaded is not None
    assert first.sequence == 1
    assert first.reason == "Best-fit judgement after checking evaluation depth."
    assert second.sequence == 2
    assert loaded.grade == run.grade
    assert loaded.teacher_reviews == (first, second)


def test_teacher_review_rejects_a_complete_essay_and_cross_review_reconstruction(
    tmp_path,
):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())

    with pytest.raises(TeacherReviewValidationError):
        store.append_teacher_review(
            run.run_id,
            8,
            f"Teacher note: {ESSAY}",
            ESSAY,
        )
    with pytest.raises(TeacherReviewValidationError):
        store.append_teacher_review(
            run.run_id,
            8,
            f"Teacher note:\n{ESSAY.swapcase().replace(' ', chr(10))}",
            ESSAY,
        )

    split_at = len(ESSAY) // 2
    first = store.append_teacher_review(
        run.run_id,
        8,
        ESSAY[:split_at],
        ESSAY,
    )
    with pytest.raises(TeacherReviewValidationError):
        store.append_teacher_review(
            run.run_id,
            8,
            ESSAY[split_at:],
            ESSAY,
        )

    loaded = store.get(run.run_id)
    assert first is not None and loaded is not None
    assert loaded.teacher_reviews == (first,)
    assert ESSAY not in loaded.teacher_reviews[0].reason


def test_teacher_review_rejects_an_essay_that_does_not_match_the_run(tmp_path):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())

    with pytest.raises(TeacherReviewValidationError):
        store.append_teacher_review(
            run.run_id,
            8,
            "A valid independent reason for the teacher's decision.",
            "A different essay body with enough characters to pass validation.",
        )

    assert store.get(run.run_id).teacher_reviews == ()


@pytest.mark.parametrize(
    ("teacher_mark", "reason"),
    (
        (True, "A boolean is not a teacher mark."),
        (13, "The mark exceeds this run maximum."),
        (8, " short "),
    ),
)
def test_teacher_review_validation_is_strict_and_unknown_runs_are_not_created(
    tmp_path,
    teacher_mark,
    reason,
):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())

    with pytest.raises(TeacherReviewValidationError):
        store.append_teacher_review(run.run_id, teacher_mark, reason, ESSAY)

    assert store.append_teacher_review(
        "00000000-0000-4000-8000-000000000000",
        8,
        "A valid review for a run that does not exist.",
        ESSAY,
    ) is None
    assert store.get(run.run_id).teacher_reviews == ()


def test_every_store_connection_enables_foreign_keys_and_triggers_block_mutation(
    tmp_path,
):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())
    review = store.append_teacher_review(
        run.run_id,
        8,
        "The recommendation is retained after review.",
        ESSAY,
    )
    assert review is not None

    with closing(store._connect()) as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    with sqlite3.connect(store.db_path) as connection:
        statements = (
            ("UPDATE marking_runs SET max_mark = 11 WHERE run_id = ?", run.run_id),
            ("DELETE FROM marking_runs WHERE run_id = ?", run.run_id),
            (
                "UPDATE teacher_reviews SET teacher_mark = 7 WHERE review_id = ?",
                review.review_id,
            ),
            ("DELETE FROM teacher_reviews WHERE review_id = ?", review.review_id),
        )
        for statement, identifier in statements:
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(statement, (identifier,))
            connection.rollback()


def test_corrupt_canonical_grade_json_is_rejected_with_a_controlled_error(tmp_path):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TRIGGER marking_runs_no_update")
        connection.execute(
            "UPDATE marking_runs SET grade_json = ? WHERE run_id = ?",
            ('{"essayText":"secret"}', run.run_id),
        )
        connection.commit()

    with pytest.raises(MarkingRunCorruptError):
        store.get(run.run_id)


def test_canonical_grade_larger_than_256_kib_is_rejected(tmp_path):
    store = _store(tmp_path)
    large_item = "x" * 1_000
    large_evidence = EvidenceOutput(
        claims=(large_item,) * 20,
        analysis_chains=(large_item,) * 20,
        contextual_application=(large_item,) * 20,
        evaluation=(large_item,) * 20,
        judgement=(large_item,) * 20,
        diagram_references=(large_item,) * 20,
        student_quotes=("x" * 500,) * 20,
    )
    oversized = _grade().model_copy(
        update={
            "evidence": large_evidence,
            "consistency_issues": (large_item,) * 128,
            "review": ReviewOutput(
                is_consistent=False,
                issues=(large_item,) * 20,
                confidence="low",
            ),
        }
    )

    with pytest.raises(MarkingRunValidationError, match="256 KiB"):
        store.create(PAPER_CODE, ESSAY, oversized)


def test_store_rejects_a_complete_essay_value_but_keeps_bounded_excerpts(tmp_path):
    store = _store(tmp_path)
    base = _grade()
    evidence_with_full_essay = base.evidence.model_copy(
        update={"student_quotes": (ESSAY,)}
    )
    privacy_violating_grade = base.model_copy(
        update={"evidence": evidence_with_full_essay}
    )

    with pytest.raises(MarkingRunValidationError, match="complete essay"):
        store.create(PAPER_CODE, ESSAY, privacy_violating_grade)


@pytest.mark.parametrize(
    "essay",
    (
        "Tax raises costs. Demand falls slowly. Welfare may still improve.",
        ESSAY,
    ),
    ids=("short-essay", "long-essay"),
)
def test_store_rejects_a_normalized_complete_essay_sharded_across_any_grade_fields(
    tmp_path,
    essay,
):
    first_end = len(essay) // 3
    second_end = 2 * len(essay) // 3
    first, second, third = (
        essay[:first_end],
        essay[first_end:second_end],
        essay[second_end:],
    )
    base = _grade()
    sharded = base.model_copy(
        update={
            "evidence": base.evidence.model_copy(
                update={"claims": (first.upper(),)}
            ),
            "rubric": base.rubric.model_copy(
                update={"strengths": (second,)}
            ),
            "consistency_issues": (third,),
            "provenance": base.provenance.model_copy(
                update={
                    "essay_sha256": hashlib.sha256(
                        essay.encode("utf-8")
                    ).hexdigest()
                }
            ),
        }
    )

    with pytest.raises(MarkingRunValidationError, match="complete essay"):
        _store(tmp_path).create(PAPER_CODE, essay, sharded)


def test_store_rejects_complete_essay_fragments_wrapped_in_free_text(tmp_path):
    essay = "alpha beta gamma delta epsilon"
    base = _grade()
    wrapped = base.model_copy(
        update={
            "evidence": base.evidence.model_copy(
                update={"claims": ("Claim: alpha beta",)}
            ),
            "rubric": base.rubric.model_copy(
                update={"strengths": ("Strength: gamma delta",)}
            ),
            "consistency_issues": ("Issue: epsilon",),
            "provenance": base.provenance.model_copy(
                update={
                    "essay_sha256": hashlib.sha256(
                        essay.encode("utf-8")
                    ).hexdigest()
                }
            ),
        }
    )

    with pytest.raises(MarkingRunValidationError, match="complete essay"):
        _store(tmp_path).create(PAPER_CODE, essay, wrapped)


def test_store_rejects_complete_essay_embedded_inside_one_longer_field(tmp_path):
    essay = "A complete private answer with enough characters."
    base = _grade()
    embedded = base.model_copy(
        update={
            "rubric": base.rubric.model_copy(
                update={
                    "strengths": (
                        f"The submitted response says {essay} in full.",
                    )
                }
            ),
            "provenance": base.provenance.model_copy(
                update={
                    "essay_sha256": hashlib.sha256(
                        essay.encode("utf-8")
                    ).hexdigest()
                }
            ),
        }
    )

    with pytest.raises(MarkingRunValidationError, match="complete essay"):
        _store(tmp_path).create(PAPER_CODE, essay, embedded)


def test_store_allows_one_bounded_excerpt_without_amplifying_repetitions(tmp_path):
    essay = "tax tax tax tax tax tax"
    base = _grade()
    bounded = base.model_copy(
        update={
            "evidence": base.evidence.model_copy(
                update={
                    "claims": ("tax tax tax",),
                    "contextual_application": ("Context is specific.",),
                    "student_quotes": ("other evidence",),
                }
            ),
            "rubric": base.rubric.model_copy(
                update={
                    "ao_judgements": tuple(
                        judgement.model_copy(
                            update={
                                "student_evidence_quotes": ("other evidence",)
                            }
                        )
                        for judgement in base.rubric.ao_judgements
                    )
                }
            ),
            "provenance": base.provenance.model_copy(
                update={
                    "essay_sha256": hashlib.sha256(
                        essay.encode("utf-8")
                    ).hexdigest()
                }
            ),
        }
    )

    created = _store(tmp_path).create(PAPER_CODE, essay, bounded)

    assert created.grade.evidence.claims == ("tax tax tax",)


@pytest.mark.parametrize(
    "grade",
    (
        _grade().model_copy(
            update={
                "provenance": _grade().provenance.model_copy(
                    update={"question_number": "2b"}
                )
            }
        ),
        _grade().model_copy(
            update={
                "provenance": _grade().provenance.model_copy(
                    update={"ocr_status": "pending"}
                )
            }
        ),
        _grade().model_copy(
            update={
                "provenance": _grade().provenance.model_copy(
                    update={"strategy_version": "client-invented-v9"}
                )
            }
        ),
        _grade().model_copy(update={"final_mark": 13}),
    ),
)
def test_store_rejects_noncanonical_or_out_of_range_grade_invariants(
    tmp_path,
    grade,
):
    with pytest.raises(MarkingRunValidationError):
        _store(tmp_path).create(PAPER_CODE, ESSAY, grade)


def test_concurrent_teacher_reviews_receive_unique_ordered_sequences(tmp_path):
    store = _store(tmp_path)
    run = store.create(PAPER_CODE, ESSAY, _grade())

    def append(index: int):
        return store.append_teacher_review(
            run.run_id,
            8,
            f"Concurrent teacher review number {index:02d} is valid.",
            ESSAY,
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        reviews = list(executor.map(append, range(8)))

    assert all(review is not None for review in reviews)
    loaded = store.get(run.run_id)
    assert loaded is not None
    assert [review.sequence for review in loaded.teacher_reviews] == list(range(1, 9))


class RecordingGradingService:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, object]] = []

    def grade(
        self,
        source_pack: QuestionSourcePack,
        essay_text: str,
        strategy_version: str,
        source_confirmed: bool = False,
        ocr_status: str = "not_applicable",
    ) -> EssayGrade:
        self.calls.append(
            {
                "source_pack": source_pack,
                "essay_text": essay_text,
                "strategy_version": strategy_version,
                "source_confirmed": source_confirmed,
                "ocr_status": ocr_status,
            }
        )
        if self.error is not None:
            raise self.error
        uncertain = (
            source_pack.verification_status != "verified"
            or source_pack.confidence < 0.8
        )
        base = _grade()
        provenance = GradeProvenance(
            paper_canonical=source_pack.paper_code.canonical,
            question_number=source_pack.question_number.canonical,
            qp_sha256=source_pack.qp_sha256,
            ms_sha256=source_pack.ms_sha256,
            parser_version=source_pack.parser_version,
            source_verification_status=source_pack.verification_status,
            source_confidence=source_pack.confidence,
            source_confirmation=source_confirmed,
            ocr_status=ocr_status,
            strategy_version=strategy_version,
            prompt_version=base.provenance.prompt_version,
            model_version=base.provenance.model_version,
            essay_sha256=hashlib.sha256(essay_text.encode("utf-8")).hexdigest(),
        )
        return EssayGrade(
            evidence=base.evidence,
            rubric=base.rubric,
            review=base.review,
            final_mark=base.final_mark,
            max_mark=base.max_mark,
            level=base.level,
            needs_review=uncertain,
            confidence="low" if uncertain else base.confidence,
            consistency_issues=(
                ("The source requires teacher review.",) if uncertain else ()
            ),
            provenance=provenance,
        )


def test_default_app_has_no_model_when_environment_factory_returns_none(monkeypatch):
    monkeypatch.setattr(app_module, "_default_grading_service", lambda: None)

    application = create_app()

    assert application.state.economics_grading_service is None


def test_default_app_uses_environment_backed_grading_service(monkeypatch):
    service = RecordingGradingService()
    monkeypatch.setattr(app_module, "_default_grading_service", lambda: service)

    application = create_app()

    assert application.state.economics_grading_service is service


def test_explicit_none_does_not_consult_environment_grading_factory(monkeypatch):
    calls: list[bool] = []
    monkeypatch.setattr(
        app_module,
        "_default_grading_service",
        lambda: calls.append(True),
    )

    application = create_app(grading_service=None)

    assert application.state.economics_grading_service is None
    assert calls == []


def _repository(tmp_path: Path) -> CorpusRepository:
    return CorpusRepository(
        tmp_path / "sources.sqlite3",
        corpus_root=tmp_path / "papers",
    )


def _source_pack(
    *,
    question_number: str = "2(b)",
    confidence: float = 0.95,
    verification_status: str = "verified",
) -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PAPER_CODE,
        question_number=QuestionNumber.parse(question_number),
        question_text="Assess whether the fictional policy improves welfare. [12]",
        max_mark=12,
        qp_pages=(2, 3),
        ms_pages=(5,),
        generic_mark_scheme_text=(
            "AO1 and AO2 are assessed jointly out of 8 marks; "
            "AO3 is assessed out of 4 marks."
        ),
        mark_scheme_text="Analyse both effects and reach a supported judgement.",
        indicative_content="Analyse both effects.",
        guidance="Accept all valid responses.",
        qp_sha256=hashlib.sha256(QP_BYTES).hexdigest(),
        ms_sha256=hashlib.sha256(MS_BYTES).hexdigest(),
        parser_version="economics-source-v3",
        confidence=confidence,
        verification_status=verification_status,
    )


def _write_assets(repository: CorpusRepository) -> None:
    directory = repository.corpus_root / "9708" / "2024"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "9708_s24_qp_22.pdf").write_bytes(QP_BYTES)
    (directory / "9708_s24_ms_22.pdf").write_bytes(MS_BYTES)


def _marking_payload(**updates: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "paperCode": "9708/22/M/J/24",
        "questionNumber": "2(b)",
        "essayText": ESSAY,
        "strategyVersion": "economics-essay-v1",
        "sourceConfirmation": False,
        "sourceSnapshot": _source_snapshot(),
        "ocrStatus": "not_applicable",
    }
    payload.update(updates)
    return payload


def _source_snapshot(
    pack: QuestionSourcePack | None = None,
) -> dict[str, object]:
    source = pack or _source_pack()
    return {
        "paperCanonical": source.paper_code.canonical,
        "questionNumber": source.question_number.canonical,
        "qpSha256": source.qp_sha256,
        "msSha256": source.ms_sha256,
        "questionPaperPages": list(source.qp_pages),
        "markSchemePages": list(source.ms_pages),
        "parserVersion": source.parser_version,
        "confidence": source.confidence,
        "verificationStatus": source.verification_status,
        "sourceFingerprint": _source_fingerprint(source),
    }


def _api_client(
    tmp_path: Path,
    *,
    pack: QuestionSourcePack | None = None,
    service: RecordingGradingService | None = None,
) -> tuple[TestClient, CorpusRepository, RecordingGradingService, MarkingRunStore]:
    repository = _repository(tmp_path)
    repository.save(pack or _source_pack())
    _write_assets(repository)
    grading_service = service or RecordingGradingService()
    store = MarkingRunStore(tmp_path / "runs.db")
    return (
        TestClient(create_app(repository, grading_service, store)),
        repository,
        grading_service,
        store,
    )


def _create_run(client: TestClient, **updates: object):
    return client.post(
        "/api/v1/economics/marking-runs",
        json=_marking_payload(**updates),
    )


def test_create_and_get_verified_run_return_the_exact_public_contract(tmp_path):
    client, _repository_value, service, store = _api_client(tmp_path)

    created_response = _create_run(client, questionNumber="2b")

    assert created_response.status_code == 201
    created = created_response.json()
    assert set(created) == {
        "runId",
        "createdAt",
        "paperCode",
        "paperCanonical",
        "questionNumber",
        "awardedMark",
        "maxMark",
        "overallLevel",
        "needsReview",
        "confidence",
        "aoJudgements",
        "strengths",
        "limitingFactors",
        "improvementActions",
        "evidence",
        "modelReview",
        "consistencyIssues",
        "provenance",
        "teacherReviews",
    }
    assert UUID(created["runId"]).version == 4
    timestamp = datetime.fromisoformat(created["createdAt"].replace("Z", "+00:00"))
    assert timestamp.utcoffset() is not None
    assert created["paperCode"] == "9708/22/M/J/24"
    assert created["paperCanonical"] == "9708_s24_22"
    assert created["questionNumber"] == "2(b)"
    assert created["awardedMark"] == 8
    assert created["maxMark"] == 12
    assert created["overallLevel"] == "L3"
    assert created["confidence"] == "high"
    assert [item["ao"] for item in created["aoJudgements"]] == [
        "AO1+AO2",
        "AO3",
    ]
    assert created["aoJudgements"][0] == _grade().rubric.ao_judgements[
        0
    ].model_dump(mode="json", by_alias=True)
    assert created["evidence"] == _grade().evidence.model_dump(
        mode="json", by_alias=True
    )
    assert created["modelReview"] == _grade().review.model_dump(
        mode="json", by_alias=True
    )
    assert created["provenance"]["sourceConfidence"] == 0.95
    assert created["teacherReviews"] == []
    assert service.calls[0]["essay_text"] == ESSAY

    loaded_response = client.get(
        f"/api/v1/economics/marking-runs/{created['runId']}"
    )
    assert loaded_response.status_code == 200
    assert loaded_response.json() == created
    assert store.get(created["runId"]).grade.evidence == _grade().evidence


@pytest.mark.parametrize(
    ("confidence", "verification_status"),
    ((0.95, "unverified"), (0.79, "verified")),
)
def test_uncertain_source_requires_confirmation_then_forces_review(
    tmp_path,
    confidence,
    verification_status,
):
    service = RecordingGradingService()
    pack = _source_pack(
        confidence=confidence,
        verification_status=verification_status,
    )
    client, _repository_value, _service, _store_value = _api_client(
        tmp_path,
        pack=pack,
        service=service,
    )

    refused = _create_run(client, sourceSnapshot=_source_snapshot(pack))

    assert refused.status_code == 409
    assert refused.json()["error"] == {
        "code": "source_confirmation_required",
        "message": "This source requires explicit confirmation before grading.",
        "details": {
            "paperCanonical": "9708_s24_22",
            "questionNumber": "2(b)",
        },
    }
    assert service.calls == []

    accepted = _create_run(
        client,
        sourceConfirmation=True,
        sourceSnapshot=_source_snapshot(pack),
    )
    assert accepted.status_code == 201
    assert accepted.json()["needsReview"] is True
    assert accepted.json()["confidence"] == "low"
    assert accepted.json()["provenance"]["sourceConfirmation"] is True


def test_marking_run_binds_the_displayed_source_snapshot_before_model_call(
    tmp_path,
):
    client, repository, service, _store_value = _api_client(tmp_path)
    displayed_snapshot = _source_snapshot()

    replacement = replace(
        _source_pack(),
        qp_pages=(7,),
        parser_version="economics-source-v4",
    )
    repository.save(replacement)

    response = _create_run(
        client,
        sourceSnapshot=displayed_snapshot,
    )

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "source_changed",
        "message": "The displayed source no longer matches the resolved source.",
        "details": {
            "paperCanonical": PAPER_CODE.canonical,
            "questionNumber": "2(b)",
        },
    }
    assert service.calls == []


def test_marking_run_accepts_an_exact_source_snapshot(tmp_path):
    client, _repository_value, service, _store_value = _api_client(tmp_path)

    response = _create_run(client, sourceSnapshot=_source_snapshot())

    assert response.status_code == 201
    assert len(service.calls) == 1


def test_source_fingerprint_detects_extracted_content_changes(tmp_path):
    client, repository, service, _store_value = _api_client(tmp_path)
    displayed_snapshot = _source_snapshot()
    repository.save(
        replace(
            _source_pack(),
            question_text="A replacement question with the same source metadata. [12]",
            mark_scheme_text="A replacement rubric with the same PDF hashes and pages.",
        )
    )

    response = _create_run(client, sourceSnapshot=displayed_snapshot)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_changed"
    assert service.calls == []


@pytest.mark.parametrize(
    ("field", "replacement"),
    (
        ("paperCanonical", "9708_s24_23"),
        ("questionNumber", "3"),
        ("qpSha256", "0" * 64),
        ("msSha256", "1" * 64),
        ("questionPaperPages", [7]),
        ("markSchemePages", [6]),
        ("parserVersion", "economics-source-v4"),
        ("confidence", 0.8),
        ("verificationStatus", "unverified"),
        ("sourceFingerprint", "2" * 64),
    ),
)
def test_any_source_snapshot_difference_fails_closed_before_grading(
    tmp_path,
    field,
    replacement,
):
    client, _repository_value, service, _store_value = _api_client(tmp_path)
    snapshot = _source_snapshot()
    snapshot[field] = replacement

    response = _create_run(client, sourceSnapshot=snapshot)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "source_changed"
    assert service.calls == []


@pytest.mark.parametrize(
    ("source_change", "expected_code"),
    (("rejected", "source_rejected"), ("stale", "source_stale"), ("missing", "source_incomplete")),
)
def test_unusable_exact_sources_never_invoke_the_grading_service(
    tmp_path,
    source_change,
    expected_code,
):
    service = RecordingGradingService()
    repository = _repository(tmp_path)
    repository.save(
        _source_pack(
            verification_status=("rejected" if source_change == "rejected" else "verified")
        )
    )
    _write_assets(repository)
    if source_change == "stale":
        (repository.corpus_root / "9708" / "2024" / "9708_s24_qp_22.pdf").write_bytes(
            b"%PDF-stale"
        )
    elif source_change == "missing":
        (repository.corpus_root / "9708" / "2024" / "9708_s24_ms_22.pdf").unlink()
    client = TestClient(
        create_app(repository, service, MarkingRunStore(tmp_path / "runs.db"))
    )

    response = _create_run(client)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == expected_code
    assert service.calls == []


def test_corrupt_index_identity_is_rejected_by_resolve_and_marking_paths(tmp_path):
    service = RecordingGradingService()
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute(
            "UPDATE economics_question_source_packs SET variant = 3 "
            "WHERE paper_canonical = ? AND question_canonical = ?",
            (PAPER_CODE.canonical, "2(b)"),
        )
        connection.commit()
    client = TestClient(
        create_app(repository, service, MarkingRunStore(tmp_path / "runs.db"))
    )

    resolved = client.get(
        "/api/v1/economics/papers/resolve",
        params={"paper_code": "9708/22/M/J/24", "question_number": "2(b)"},
    )
    marked = _create_run(client)

    expected_error = {
        "code": "source_stale",
        "message": "The indexed source pack no longer matches the canonical assets.",
        "details": {
            "paperCanonical": "9708_s24_22",
            "questionNumber": "2(b)",
            "reason": "index_identity_mismatch",
        },
    }
    assert resolved.status_code == 409
    assert resolved.json()["error"] == expected_error
    assert marked.status_code == 409
    assert marked.json()["error"] == expected_error
    assert service.calls == []


@pytest.mark.parametrize(
    "corruption_sql",
    (
        "UPDATE economics_question_source_packs SET question_canonical = 'broken'",
        "UPDATE economics_question_source_packs SET session = 'x'",
        "UPDATE economics_question_source_packs SET qp_pages_json = 'null'",
    ),
    ids=("available-row", "invalid-identity", "invalid-page-json-shape"),
)
def test_corrupt_source_rows_fail_closed_on_resolve_and_marking_paths(
    tmp_path,
    corruption_sql,
):
    service = RecordingGradingService()
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute(corruption_sql)
        connection.commit()
    client = TestClient(
        create_app(repository, service, MarkingRunStore(tmp_path / "runs.db")),
        raise_server_exceptions=False,
    )

    resolved = client.get(
        "/api/v1/economics/papers/resolve",
        params={"paper_code": "9708/22/M/J/24", "question_number": "2(b)"},
    )
    marked = _create_run(client)

    expected_error = {
        "code": "source_stale",
        "message": "The indexed source pack no longer matches the canonical assets.",
        "details": {
            "paperCanonical": "9708_s24_22",
            "questionNumber": "2(b)",
            "reason": "index_corrupt",
        },
    }
    assert resolved.status_code == 409
    assert resolved.json()["error"] == expected_error
    assert marked.status_code == 409
    assert marked.json()["error"] == expected_error
    assert service.calls == []


@pytest.mark.parametrize("route", ("resolve", "create-run"))
@pytest.mark.parametrize(
    "error_type",
    (OSError, sqlite3.OperationalError),
    ids=("os-error", "sqlite-error"),
)
def test_source_repository_factory_failures_return_safe_storage_unavailable(
    tmp_path,
    route,
    error_type,
):
    service = RecordingGradingService()
    application = create_app(
        repository=None,
        grading_service=service,
        run_store=MarkingRunStore(tmp_path / "runs.db"),
    )

    def unavailable_repository():
        raise error_type("secret source database location")

    application.state.economics_repository_factory = unavailable_repository
    client = TestClient(application, raise_server_exceptions=False)

    if route == "resolve":
        response = client.get(
            "/api/v1/economics/papers/resolve",
            params={
                "paper_code": "9708/22/M/J/24",
                "question_number": "2(b)",
            },
        )
    else:
        response = _create_run(client)

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "storage_unavailable",
            "message": "The Economics storage service is unavailable.",
            "details": {},
        }
    }
    assert "secret" not in response.text
    assert service.calls == []


@pytest.mark.parametrize("route", ("resolve", "create-run"))
@pytest.mark.parametrize(
    "repository_method",
    ("available_question_numbers", "resolve"),
)
def test_source_repository_query_failures_return_safe_storage_unavailable(
    tmp_path,
    monkeypatch,
    route,
    repository_method,
):
    service = RecordingGradingService()
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)

    def unavailable_query(*_args, **_kwargs):
        raise sqlite3.OperationalError("secret source database location")

    monkeypatch.setattr(repository, repository_method, unavailable_query)
    client = TestClient(
        create_app(repository, service, MarkingRunStore(tmp_path / "runs.db")),
        raise_server_exceptions=False,
    )

    if route == "resolve":
        response = client.get(
            "/api/v1/economics/papers/resolve",
            params={
                "paper_code": "9708/22/M/J/24",
                "question_number": "2(b)",
            },
        )
    else:
        response = _create_run(client)

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "storage_unavailable",
            "message": "The Economics storage service is unavailable.",
            "details": {},
        }
    }
    assert "secret" not in response.text
    assert service.calls == []


def test_missing_model_and_resolve_only_traffic_do_not_create_the_run_database(
    tmp_path,
):
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)
    run_db = tmp_path / "lazy" / "economics.db"
    factory_calls: list[bool] = []
    application = create_app(repository, grading_service=None, run_store=None)

    def make_store() -> MarkingRunStore:
        factory_calls.append(True)
        return MarkingRunStore(run_db)

    application.state.economics_run_store_factory = make_store
    client = TestClient(application)

    resolved = client.get(
        "/api/v1/economics/papers/resolve",
        params={"paper_code": "9708/22/M/J/24", "question_number": "2(b)"},
    )
    unavailable = _create_run(client)

    assert resolved.status_code == 200
    assert unavailable.status_code == 503
    assert unavailable.json() == {
        "error": {
            "code": "model_not_configured",
            "message": "No Economics grading model is configured.",
            "details": {},
        }
    }
    assert factory_calls == []
    assert not run_db.exists()


@pytest.mark.parametrize(
    ("payload_update", "field"),
    (
        ({"sourceConfirmation": 1}, "sourceConfirmation"),
        ({"essayText": 123}, "essayText"),
        ({"ocrStatus": "pending"}, "ocrStatus"),
        ({"strategyVersion": "client-invented-v9"}, "strategyVersion"),
        ({"runId": "00000000-0000-4000-8000-000000000000"}, "body"),
    ),
)
def test_create_request_is_strict_allowlisted_and_cannot_inject_server_fields(
    tmp_path,
    payload_update,
    field,
):
    client, _repository_value, service, _store_value = _api_client(tmp_path)

    response = _create_run(client, **payload_update)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_input"
    assert field in response.json()["error"]["details"]["fields"]
    assert service.calls == []


def test_source_snapshot_is_required_and_uses_canonical_page_lists(tmp_path):
    client, _repository_value, service, _store_value = _api_client(tmp_path)
    missing = _marking_payload()
    missing.pop("sourceSnapshot")
    duplicate = _marking_payload()
    duplicate["sourceSnapshot"]["questionPaperPages"] = [2, 2]

    missing_response = client.post(
        "/api/v1/economics/marking-runs",
        json=missing,
    )
    duplicate_response = client.post(
        "/api/v1/economics/marking-runs",
        json=duplicate,
    )

    assert missing_response.status_code == 400
    assert missing_response.json()["error"]["details"] == {
        "fields": ["sourceSnapshot"]
    }
    assert duplicate_response.status_code == 400
    assert duplicate_response.json()["error"]["details"] == {
        "fields": ["questionPaperPages"]
    }
    assert service.calls == []


def test_snake_case_create_fields_are_rejected_without_echoing_the_essay(tmp_path):
    client, _repository_value, service, _store_value = _api_client(tmp_path)
    secret_essay = "secret essay content that must never appear in an error"
    payload = _marking_payload()
    payload.pop("essayText")
    payload["essay_text"] = secret_essay

    response = client.post("/api/v1/economics/marking-runs", json=payload)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_input"
    assert "essayText" in response.json()["error"]["details"]["fields"]
    assert secret_essay not in response.text
    assert service.calls == []


def test_teacher_review_endpoint_is_append_only_and_returns_exact_shape(tmp_path):
    client, _repository_value, _service, _store_value = _api_client(tmp_path)
    run = _create_run(client).json()

    first_response = client.post(
        f"/api/v1/economics/marking-runs/{run['runId']}/teacher-review",
        json={
            "teacherMark": 9,
            "reason": "  Best-fit judgement after checking evaluation depth.  ",
            "essayText": ESSAY,
        },
    )
    second_response = client.post(
        f"/api/v1/economics/marking-runs/{run['runId']}/teacher-review",
        json={
            "teacherMark": 8,
            "reason": "The original recommendation is defensible too.",
            "essayText": ESSAY,
        },
    )

    assert first_response.status_code == 201
    first = first_response.json()
    assert set(first) == {
        "reviewId",
        "runId",
        "sequence",
        "createdAt",
        "teacherMark",
        "reason",
    }
    assert first["sequence"] == 1
    assert first["reason"] == "Best-fit judgement after checking evaluation depth."
    assert second_response.json()["sequence"] == 2
    loaded = client.get(
        f"/api/v1/economics/marking-runs/{run['runId']}"
    ).json()
    assert loaded["awardedMark"] == run["awardedMark"]
    assert loaded["teacherReviews"] == [first, second_response.json()]


def test_teacher_review_endpoint_requires_the_matching_essay_without_persisting_it(
    tmp_path,
):
    client, _repository_value, _service, store = _api_client(tmp_path)
    run = _create_run(client, sourceSnapshot=_source_snapshot()).json()
    endpoint = (
        f"/api/v1/economics/marking-runs/{run['runId']}/teacher-review"
    )

    accepted = client.post(
        endpoint,
        json={
            "teacherMark": 9,
            "reason": "Best-fit judgement after checking evaluation depth.",
            "essayText": ESSAY,
        },
    )
    leaked = client.post(
        endpoint,
        json={
            "teacherMark": 9,
            "reason": f"Do not persist this: {ESSAY}",
            "essayText": ESSAY,
        },
    )

    assert accepted.status_code == 201
    assert leaked.status_code == 400
    assert leaked.json()["error"]["code"] == "invalid_input"
    with sqlite3.connect(store.db_path) as connection:
        reasons = [
            row[0]
            for row in connection.execute(
                "SELECT reason FROM teacher_reviews WHERE run_id = ?",
                (run["runId"],),
            )
        ]
    assert reasons == ["Best-fit judgement after checking evaluation depth."]
    assert ESSAY not in "".join(reasons)


@pytest.mark.parametrize(
    "body",
    (
        {
            "teacherMark": True,
            "reason": "A boolean must not be accepted here.",
            "essayText": ESSAY,
        },
        {
            "teacherMark": "8",
            "reason": "A numeric string must not be accepted.",
            "essayText": ESSAY,
        },
        {
            "teacherMark": 13,
            "reason": "This mark exceeds the immutable maximum.",
            "essayText": ESSAY,
        },
        {"teacherMark": 8, "reason": " short ", "essayText": ESSAY},
        {
            "teacher_mark": 8,
            "reason": "Snake case must not be accepted here.",
            "essayText": ESSAY,
        },
        {
            "teacherMark": 8,
            "reason": "A valid reason is present.",
            "essayText": ESSAY,
            "runId": "x",
        },
    ),
)
def test_teacher_review_request_validation_is_strict(tmp_path, body):
    client, _repository_value, _service, _store_value = _api_client(tmp_path)
    run_id = _create_run(client).json()["runId"]

    response = client.post(
        f"/api/v1/economics/marking-runs/{run_id}/teacher-review",
        json=body,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_input"
    assert "query" not in response.json()["error"]["details"]["fields"]


@pytest.mark.parametrize("method", ("get", "review"))
def test_unknown_and_malformed_run_ids_fail_safely(tmp_path, method):
    client, _repository_value, _service, _store_value = _api_client(tmp_path)
    if method == "get":
        malformed = client.get("/api/v1/economics/marking-runs/not-a-uuid")
        unknown = client.get(
            "/api/v1/economics/marking-runs/00000000-0000-4000-8000-000000000000"
        )
    else:
        body = {
            "teacherMark": 8,
            "reason": "This review target does not exist.",
            "essayText": ESSAY,
        }
        malformed = client.post(
            "/api/v1/economics/marking-runs/not-a-uuid/teacher-review", json=body
        )
        unknown = client.post(
            "/api/v1/economics/marking-runs/00000000-0000-4000-8000-000000000000/teacher-review",
            json=body,
        )

    assert malformed.status_code == 400
    assert malformed.json()["error"]["details"] == {"fields": ["runId"]}
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "marking_run_not_found"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    (
        (GradingInputError("secret input detail"), 422, "grading_input_invalid"),
        (GradingModelOutputError("secret model output"), 502, "invalid_model_output"),
        (RuntimeError("secret provider credential"), 502, "grading_model_failed"),
    ),
)
def test_grading_failures_use_safe_exact_errors(tmp_path, error, status, code):
    service = RecordingGradingService(error)
    client, _repository_value, _service, _store_value = _api_client(
        tmp_path, service=service
    )

    response = _create_run(client)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "secret" not in response.text


def test_provider_failure_does_not_expose_credentials_or_essay_text(tmp_path):
    service = RecordingGradingService(RuntimeError("sk-secret private essay"))
    client, _repository_value, _service, _store_value = _api_client(
        tmp_path, service=service
    )

    response = _create_run(client)

    assert response.status_code == 502
    assert response.json() == {
        "error": {
            "code": "grading_model_failed",
            "message": "The Economics grading model failed.",
            "details": {},
        }
    }
    assert "sk-secret" not in response.text
    assert "private essay" not in response.text


def test_content_length_guard_rejects_oversized_requests_before_grading(tmp_path):
    client, _repository_value, service, _store_value = _api_client(tmp_path)

    response = client.post(
        "/api/v1/economics/marking-runs",
        content=b"{}",
        headers={"content-type": "application/json", "content-length": "131073"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert service.calls == []


def test_wrong_question_never_invokes_the_model_or_guesses_a_source(tmp_path):
    client, _repository_value, service, _store_value = _api_client(tmp_path)

    response = _create_run(client, questionNumber="3")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "question_not_found"
    assert response.json()["error"]["details"]["availableQuestionNumbers"] == [
        "2(b)"
    ]
    assert service.calls == []


def test_invalid_grade_provenance_is_not_persisted_or_exposed(tmp_path):
    class InvalidProvenanceService(RecordingGradingService):
        def grade(self, *args, **kwargs):
            grade = super().grade(*args, **kwargs)
            return grade.model_copy(
                update={
                    "provenance": grade.provenance.model_copy(
                        update={"essay_sha256": "0" * 64}
                    )
                }
            )

    service = InvalidProvenanceService()
    client, _repository_value, _service, store = _api_client(
        tmp_path,
        service=service,
    )

    response = _create_run(client)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "invalid_model_output"
    with sqlite3.connect(store.db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM marking_runs").fetchone()[0] == 0


def test_api_rejects_a_complete_essay_sharded_across_model_output_fields(tmp_path):
    class ShardedEssayService(RecordingGradingService):
        def grade(
            self,
            source_pack,
            essay_text,
            strategy_version,
            source_confirmed=False,
            ocr_status="not_applicable",
        ):
            grade = super().grade(
                source_pack,
                essay_text,
                strategy_version,
                source_confirmed=source_confirmed,
                ocr_status=ocr_status,
            )
            first_end = len(essay_text) // 3
            second_end = 2 * len(essay_text) // 3
            return grade.model_copy(
                update={
                    "evidence": grade.evidence.model_copy(
                        update={"claims": (essay_text[:first_end],)}
                    ),
                    "rubric": grade.rubric.model_copy(
                        update={
                            "strengths": (
                                essay_text[first_end:second_end],
                            )
                        }
                    ),
                    "review": grade.review.model_copy(
                        update={"issues": (essay_text[second_end:],)}
                    ),
                }
            )

    service = ShardedEssayService()
    client, _repository_value, _service, store = _api_client(
        tmp_path,
        service=service,
    )

    response = _create_run(client)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "invalid_model_output"
    with sqlite3.connect(store.db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM marking_runs").fetchone()[0] == 0


def test_api_rejects_complete_essay_embedded_inside_model_feedback(tmp_path):
    class EmbeddedEssayService(RecordingGradingService):
        def grade(
            self,
            source_pack,
            essay_text,
            strategy_version,
            source_confirmed=False,
            ocr_status="not_applicable",
        ):
            grade = super().grade(
                source_pack,
                essay_text,
                strategy_version,
                source_confirmed=source_confirmed,
                ocr_status=ocr_status,
            )
            return grade.model_copy(
                update={
                    "rubric": grade.rubric.model_copy(
                        update={
                            "strengths": (
                                f"The submitted response says {essay_text} in full.",
                            )
                        }
                    )
                }
            )

    service = EmbeddedEssayService()
    client, _repository_value, _service, store = _api_client(
        tmp_path,
        service=service,
    )

    response = _create_run(client)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "invalid_model_output"
    with sqlite3.connect(store.db_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM marking_runs").fetchone()[0] == 0


def test_corrupt_run_and_unavailable_storage_use_controlled_safe_errors(tmp_path):
    client, _repository_value, _service, store = _api_client(tmp_path)
    run_id = _create_run(client).json()["runId"]
    with sqlite3.connect(store.db_path) as connection:
        connection.execute("DROP TRIGGER marking_runs_no_update")
        connection.execute(
            "UPDATE marking_runs SET max_mark = 11 WHERE run_id = ?",
            (run_id,),
        )
        connection.commit()

    corrupt = client.get(f"/api/v1/economics/marking-runs/{run_id}")

    assert corrupt.status_code == 500
    assert corrupt.json() == {
        "error": {
            "code": "marking_run_corrupt",
            "message": "The stored marking run is corrupt.",
            "details": {},
        }
    }

    class UnavailableStore:
        def create(self, *_args, **_kwargs):
            raise sqlite3.OperationalError("secret storage location")

    repository = _repository(tmp_path / "unavailable")
    repository.save(_source_pack())
    _write_assets(repository)
    unavailable_client = TestClient(
        create_app(repository, RecordingGradingService(), UnavailableStore())
    )
    unavailable = _create_run(unavailable_client)

    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "storage_unavailable"
    assert "secret" not in unavailable.text


def test_openapi_omits_framework_422_responses_but_keeps_business_422():
    schema = create_app().openapi()
    paths = schema["paths"]
    create_operation = paths["/api/v1/economics/marking-runs"]["post"]

    assert create_operation["responses"]["422"]["content"][
        "application/json"
    ]["schema"] == {"$ref": "#/components/schemas/ErrorResponse"}
    resolve_responses = paths["/api/v1/economics/papers/resolve"]["get"][
        "responses"
    ]
    assert "422" not in resolve_responses
    assert resolve_responses["503"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ErrorResponse"}
    assert "422" not in paths["/api/v1/economics/marking-runs/{run_id}"][
        "get"
    ]["responses"]
    assert "422" not in paths[
        "/api/v1/economics/marking-runs/{run_id}/teacher-review"
    ]["post"]["responses"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]
    assert "ValidationError" not in schema["components"]["schemas"]
