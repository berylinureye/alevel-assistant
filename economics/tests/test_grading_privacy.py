from __future__ import annotations

from economics.grading.models import (
    AOJudgement,
    EssayGrade,
    EvidenceOutput,
    GradeProvenance,
    OverallJudgement,
    ReviewOutput,
    RubricOutput,
)
from economics.grading.privacy import reconstructs_complete_essay


_FILLER_QUOTE = "12345678"


def _evidence(*, claims: tuple[str, ...] = ()) -> EvidenceOutput:
    return EvidenceOutput(
        claims=claims,
        analysis_chains=(),
        contextual_application=(),
        evaluation=(),
        judgement=(),
        diagram_references=(),
        student_quotes=(_FILLER_QUOTE,),
    )


def _rubric(*, strengths: tuple[str, ...] = ("1234",)) -> RubricOutput:
    judgements = tuple(
        AOJudgement(
            ao=ao,
            mark=mark,
            max_mark=maximum,
            level="L1",
            rationale="1234",
            student_evidence_quotes=(_FILLER_QUOTE,),
            rubric_references=("1234",),
        )
        for ao, mark, maximum in (("AO1+AO2", 1, 8), ("AO3", 1, 4))
    )
    return RubricOutput(
        ao_judgements=judgements,
        overall=OverallJudgement(awarded=2, max_mark=12, level="L1"),
        strengths=strengths,
        limiting_factors=("1234",),
        improvement_actions=("5678",),
    )


def _grade(*, model_version: str) -> EssayGrade:
    return EssayGrade(
        evidence=_evidence(),
        rubric=_rubric(),
        review=ReviewOutput(is_consistent=True, issues=(), confidence="high"),
        final_mark=2,
        max_mark=12,
        level="L1",
        needs_review=False,
        confidence="high",
        consistency_issues=(),
        provenance=GradeProvenance(
            paper_canonical="9708/22/M/J/24",
            question_number="2(b)",
            qp_sha256="0" * 64,
            ms_sha256="1" * 64,
            parser_version="parser-v1",
            source_verification_status="verified",
            source_confidence=1.0,
            source_confirmation=False,
            ocr_status="not_applicable",
            strategy_version="strategy-v1",
            prompt_version="prompt-v1",
            model_version=model_version,
            essay_sha256="2" * 64,
        ),
    )


def test_arbitrary_double_sided_wrappers_cannot_hide_cross_field_shards():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(claims=("PREFIX abcdefghij SUFFIX",))
    rubric = _rubric(strengths=("PREFIX klmnopqrst SUFFIX",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_label_delimiters_remain_supported_without_being_required():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(claims=("Claim: abcdefghij",))
    rubric = _rubric(strengths=("klmnopqrst: End",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_label_match_does_not_hide_another_wrapped_span_in_the_same_field():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(claims=("a: [bcdefghij]",))
    rubric = _rubric(strengths=("[klmnopqrst]",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_one_to_three_character_wrapped_shards_cannot_reconstruct_essay():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(
        claims=("[abc]", "'def'", "—ghi—", '"j"')
    )
    rubric = _rubric(
        strengths=("(klm)", "'nop'", "[qrs]", "—t")
    )

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_punctuation_wrappers_cannot_hide_cross_field_shards():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(claims=("[abcdefghij]",))
    rubric = _rubric(strengths=("(klmnopqrst)",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_mixed_single_sided_wrappers_cannot_hide_cross_field_shards():
    essay_text = "abcdefghijklmnopqrst"
    evidence = _evidence(claims=('"abcdefghij',))
    rubric = _rubric(strengths=("klmnopqrst—",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_failed_prefix_match_does_not_skip_an_overlapping_shard_start():
    essay_text = "xabcdefgYabcdefghijZ"
    assert len(essay_text) == 20
    evidence = _evidence(
        claims=("QQQxabcdefghijWWW", "xabcdefgY")
    )
    rubric = _rubric(strengths=("Z",))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_overlapping_candidates_share_authored_capacity_without_losing_edges():
    essay_text = "abcdef123456789defXZ"
    assert len(essay_text) == 20
    evidence = _evidence(
        claims=("[abcdefX]", "abcdef", "123456789", "Z")
    )

    assert reconstructs_complete_essay(essay_text, evidence) is True


def test_overlapping_candidates_do_not_duplicate_shared_authored_characters():
    essay_text = "abcdef123456789defXZ"
    evidence = _evidence(
        claims=("[abcdefX]", "123456789", "Z")
    )

    assert reconstructs_complete_essay(essay_text, evidence) is False


def test_ineligible_longest_match_does_not_hide_isolated_short_prefix():
    essay_text = "q!123456789abcdefghi"
    assert len(essay_text) == 20
    evidence = _evidence(
        claims=("[q!Z]", "!123456789abcdefghi")
    )

    assert reconstructs_complete_essay(essay_text, evidence) is True


def test_arbitrary_wrapper_cannot_hide_complete_essay_in_model_version():
    essay_text = "abcdefghijklmnopqrst"
    grade = _grade(model_version=f"PREFIX {essay_text} SUFFIX")

    assert reconstructs_complete_essay(essay_text, grade) is True


def test_nfkc_combining_sequence_split_between_fields_is_compositional():
    essay_text = "a" * 9 + "e\u0301" + "b" * 9
    assert len(essay_text) == 20
    evidence = _evidence(claims=(essay_text[:10],))
    rubric = _rubric(strengths=(essay_text[10:],))

    assert reconstructs_complete_essay(essay_text, evidence, rubric) is True


def test_one_wrapped_repeated_excerpt_is_counted_once():
    essay_text = "tax tax tax tax tax tax"
    evidence = _evidence(claims=("[tax tax tax]",))

    assert reconstructs_complete_essay(essay_text, evidence) is False


def test_maximum_length_wrapped_fragment_scan_is_bounded():
    essay_text = "a" * 49_999 + "b"
    evidence = _evidence(claims=("[" + "a" * 998 + "]",))

    assert reconstructs_complete_essay(essay_text, evidence) is False
