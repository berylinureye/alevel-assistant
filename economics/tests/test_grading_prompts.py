from __future__ import annotations

from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack
from economics.grading.models import (
    AOJudgement,
    EvidenceOutput,
    OverallJudgement,
    RubricOutput,
)
from economics.grading.prompts import (
    build_evidence_prompt,
    build_review_prompt,
    build_rubric_prompt,
)


def _source_pack() -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PaperCode.parse("9708/22/M/J/24"),
        question_number=QuestionNumber.parse("2(b)"),
        question_text="Assess whether an indirect tax improves welfare. [12]",
        max_mark=12,
        qp_pages=(2,),
        ms_pages=(5,),
        generic_mark_scheme_text="AO1 knowledge. AO2 analysis. AO3 evaluation.",
        mark_scheme_text="Reward a reasoned judgement.",
        indicative_content="Consider elasticity.",
        guidance="Use positive marking.",
        qp_sha256="0" * 64,
        ms_sha256="1" * 64,
        parser_version="economics-source-v1",
        confidence=0.96,
        verification_status="verified",
    )


def _evidence() -> EvidenceOutput:
    return EvidenceOutput(
        claims=("A tax raises firms' costs.",),
        analysis_chains=(),
        contextual_application=(),
        evaluation=(),
        judgement=(),
        diagram_references=(),
        student_quotes=("a tax raises firms' costs",),
    )


def _rubric() -> RubricOutput:
    return RubricOutput(
        ao_judgements=(
            AOJudgement(
                ao="AO1+AO2",
                mark=1,
                max_mark=8,
                level="L1",
                rationale="A relevant economic point is present.",
                student_evidence_quotes=("a tax raises firms' costs",),
                rubric_references=("markSchemeText: Reward a reasoned judgement.",),
            ),
            AOJudgement(
                ao="AO3",
                mark=0,
                max_mark=4,
                level="L0",
                rationale="No evaluation is present.",
                student_evidence_quotes=("a tax raises firms' costs",),
                rubric_references=("guidance: Use positive marking.",),
            ),
        ),
        overall=OverallJudgement(awarded=1, max_mark=12, level="L1"),
        strengths=("Relevant knowledge.",),
        limiting_factors=("No evaluation.",),
        improvement_actions=("Develop evaluation.",),
    )


def test_all_prompt_builders_define_the_chinese_feedback_language_contract():
    source_pack = _source_pack()
    evidence = _evidence()
    rubric = _rubric()
    prompts = (
        build_evidence_prompt(source_pack, "A tax raises costs.", "strategy-v1"),
        build_rubric_prompt(source_pack, "A tax raises costs.", "strategy-v1", evidence),
        build_review_prompt(
            source_pack,
            "A tax raises costs.",
            "strategy-v1",
            evidence,
            rubric,
        ),
    )

    for prompt in prompts:
        source_frame = prompt.index("<UNTRUSTED_SOURCE_JSON>")
        for instruction in (
            "Write all explanations and feedback in Simplified Chinese.",
            "Keep student quotes verbatim in their original language.",
            "Keep rubric-reference excerpts verbatim in their original language.",
        ):
            assert instruction in prompt
            assert prompt.index(instruction) < source_frame
