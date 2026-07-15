"""Evidence-first three-pass grading with deterministic consistency checks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
import hashlib
from itertools import product
import json
import re
from typing import TypeVar

from pydantic import ValidationError

from economics.domain.sources import QuestionSourcePack

from .models import (
    EssayGrade,
    EvidenceOutput,
    GradeProvenance,
    ReviewOutput,
    RubricOutput,
    StrictStructuredModel,
    StructuredModelClient,
)
from .prompts import (
    PROMPT_VERSION,
    build_evidence_prompt,
    build_review_prompt,
    build_rubric_prompt,
)


MIN_ESSAY_CHARS = 20
MAX_ESSAY_CHARS = 50_000
MIN_SOURCE_CONFIDENCE_WITHOUT_CONFIRMATION = 0.8

_AO_COMPONENTS = {
    "AO1": frozenset(("AO1",)),
    "AO2": frozenset(("AO2",)),
    "AO3": frozenset(("AO3",)),
    "AO1+AO2": frozenset(("AO1", "AO2")),
}
_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", re.ASCII)


class GradingInputError(ValueError):
    """Raised before generation when grounded grading inputs are unsafe."""


class GradingModelOutputError(ValueError):
    """Raised when a model violates a strict structured-output contract."""


OutputModel = TypeVar("OutputModel", bound=StrictStructuredModel)


def _validate_model_output(
    stage: str,
    expected: type[OutputModel],
    output: object,
) -> OutputModel:
    try:
        if type(output) is expected:
            return expected.model_validate_json(
                output.model_dump_json(by_alias=True),
                strict=True,
            )
        if isinstance(output, str):
            return expected.model_validate_json(output, strict=True)
        if isinstance(output, Mapping):
            payload = json.dumps(output, ensure_ascii=False, allow_nan=False)
            return expected.model_validate_json(payload, strict=True)
    except (TypeError, ValueError, ValidationError) as exc:
        raise GradingModelOutputError(
            f"{stage} model output failed strict validation"
        ) from exc

    raise GradingModelOutputError(
        f"{stage} model output must be a {expected.__name__} or JSON object"
    )


def _normalise_reference(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _reference_excerpt(reference: str) -> str:
    prefixes = (
        "generic mark scheme:",
        "generic_mark_scheme_text:",
        "mark scheme:",
        "mark_scheme_text:",
        "indicative content:",
        "indicative_content:",
        "guidance:",
    )
    normalised = _normalise_reference(reference)
    for prefix in prefixes:
        if normalised.startswith(prefix):
            return normalised[len(prefix) :].strip()
    return normalised


def _deduplicate(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _source_ao_allocation(
    source_pack: QuestionSourcePack,
) -> dict[str, int] | None:
    """Prefer the exact question block; use generic text only if unambiguous."""

    exact_candidates = _ao_allocation_candidates(source_pack.mark_scheme_text)
    if len(exact_candidates) == 1:
        return dict(next(iter(exact_candidates)))
    if exact_candidates:
        return None

    generic_candidates = _ao_allocation_candidates(
        source_pack.generic_mark_scheme_text
    )
    if len(generic_candidates) == 1:
        return dict(next(iter(generic_candidates)))
    return None


def _ao_allocation_candidates(
    text: str,
) -> set[tuple[tuple[str, int], ...]]:
    """Return complete allocations found wholly within one source text block."""

    normalised = _normalise_reference(text)
    candidates: set[tuple[tuple[str, int], ...]] = set()
    grouped_matches = re.findall(
        r"\bao1\s*(?:and|\+)\s*ao2\b.{0,120}?"
        r"\b(?:out of|up to)\s*(\d+)\s*marks?\b.{0,160}?"
        r"\bao3\b.{0,80}?\b(?:out of|up to)\s*(\d+)\s*marks?\b",
        normalised,
    )
    for joint_maximum, ao3_maximum in grouped_matches:
        candidates.add(
            (
                ("AO1+AO2", int(joint_maximum)),
                ("AO3", int(ao3_maximum)),
            )
        )

    separate_values: dict[str, set[int]] = {
        "AO1": set(),
        "AO2": set(),
        "AO3": set(),
    }
    for maximum, ao in re.findall(
        r"\b(?:up to|out of)\s*(\d+)\s*marks?\s+for\s+(ao[123])\b",
        normalised,
    ):
        separate_values[ao.upper()].add(int(maximum))
    if all(separate_values.values()):
        for ao1, ao2, ao3 in product(
            separate_values["AO1"],
            separate_values["AO2"],
            separate_values["AO3"],
        ):
            candidates.add((("AO1", ao1), ("AO2", ao2), ("AO3", ao3)))
    return candidates


class GradingService:
    """Grade one response against one already-resolved source pack."""

    def __init__(self, model_client: StructuredModelClient) -> None:
        self._model_client = model_client

    def grade(
        self,
        source_pack: QuestionSourcePack,
        essay_text: str,
        strategy_version: str,
        source_confirmed: bool = False,
        ocr_status: str = "not_applicable",
    ) -> EssayGrade:
        """Run evidence, rubric, and review passes in that fixed order."""

        pack, source_requires_review = self._validate_inputs(
            source_pack,
            essay_text,
            strategy_version,
            source_confirmed,
            ocr_status,
        )
        model_version = self._model_version()

        evidence = _validate_model_output(
            "evidence",
            EvidenceOutput,
            self._model_client.generate(
                "evidence",
                build_evidence_prompt(pack, essay_text, strategy_version),
                EvidenceOutput,
            ),
        )
        rubric = _validate_model_output(
            "rubric",
            RubricOutput,
            self._model_client.generate(
                "rubric",
                build_rubric_prompt(pack, essay_text, strategy_version, evidence),
                RubricOutput,
            ),
        )
        review = _validate_model_output(
            "review",
            ReviewOutput,
            self._model_client.generate(
                "review",
                build_review_prompt(
                    pack,
                    essay_text,
                    strategy_version,
                    evidence,
                    rubric,
                ),
                ReviewOutput,
            ),
        )

        issues = self._consistency_issues(pack, essay_text, evidence, rubric, review)
        if source_requires_review:
            issues.append(
                "The source extraction was unverified or low-confidence and was "
                "graded only after explicit confirmation."
            )
        if review.confidence == "low":
            issues.append("The model review reported low confidence.")
        final_issues = _deduplicate(issues)
        needs_review = bool(final_issues)
        confidence = "low" if needs_review else review.confidence

        source_max = pack.max_mark
        assert source_max is not None
        recommended_mark = min(rubric.overall.awarded, source_max)
        provenance = GradeProvenance(
            paper_canonical=pack.paper_code.canonical,
            question_number=pack.question_number.canonical,
            qp_sha256=pack.qp_sha256,
            ms_sha256=pack.ms_sha256,
            parser_version=pack.parser_version,
            source_verification_status=pack.verification_status,
            source_confidence=float(pack.confidence),
            source_confirmation=source_confirmed,
            ocr_status=ocr_status,
            strategy_version=strategy_version,
            prompt_version=PROMPT_VERSION,
            model_version=model_version,
            essay_sha256=hashlib.sha256(essay_text.encode("utf-8")).hexdigest(),
        )
        return EssayGrade(
            evidence=evidence,
            rubric=rubric,
            review=review,
            final_mark=recommended_mark,
            max_mark=source_max,
            level=rubric.overall.level,
            needs_review=needs_review,
            confidence=confidence,
            consistency_issues=final_issues,
            provenance=provenance,
        )

    def _validate_inputs(
        self,
        source_pack: QuestionSourcePack,
        essay_text: str,
        strategy_version: str,
        source_confirmed: bool,
        ocr_status: str,
    ) -> tuple[QuestionSourcePack, bool]:
        if type(source_pack) is not QuestionSourcePack:
            raise GradingInputError("A valid question source pack is required.")
        try:
            pack = replace(source_pack)
        except (TypeError, ValueError) as exc:
            raise GradingInputError("The question source pack failed integrity checks.") from exc
        if pack.verification_status == "rejected":
            raise GradingInputError("A rejected question source pack cannot be graded.")
        if pack.max_mark is None:
            raise GradingInputError("The question source pack is missing its maximum mark.")
        if type(source_confirmed) is not bool:
            raise GradingInputError("source_confirmed must be a strict boolean.")

        uncertain_source = (
            pack.verification_status == "unverified"
            or pack.confidence < MIN_SOURCE_CONFIDENCE_WITHOUT_CONFIRMATION
        )
        if uncertain_source and not source_confirmed:
            raise GradingInputError(
                "This source requires explicit source confirmation before grading."
            )

        if type(essay_text) is not str:
            raise GradingInputError("The essay must be a strict string.")
        if not essay_text.strip():
            raise GradingInputError("The essay must contain non-whitespace text.")
        if not MIN_ESSAY_CHARS <= len(essay_text) <= MAX_ESSAY_CHARS:
            raise GradingInputError(
                f"The essay must contain {MIN_ESSAY_CHARS} to "
                f"{MAX_ESSAY_CHARS} characters."
            )
        for name, value, maximum in (
            ("strategy_version", strategy_version, 128),
            ("ocr_status", ocr_status, 64),
        ):
            if (
                type(value) is not str
                or len(value) > maximum
                or _SAFE_TOKEN.fullmatch(value) is None
            ):
                raise GradingInputError(
                    f"{name} must be a safe ASCII version token of at most "
                    f"{maximum} characters."
                )
        return pack, uncertain_source

    def _model_version(self) -> str:
        model_version = self._model_client.model_version
        if (
            type(model_version) is not str
            or not model_version.strip()
            or len(model_version) > 128
        ):
            raise GradingInputError(
                "The structured model client must expose a non-empty model_version."
            )
        return model_version

    @staticmethod
    def _consistency_issues(
        source_pack: QuestionSourcePack,
        essay_text: str,
        evidence: EvidenceOutput,
        rubric: RubricOutput,
        review: ReviewOutput,
    ) -> list[str]:
        issues: list[str] = []
        component_coverage: Counter[str] = Counter()
        for judgement in rubric.ao_judgements:
            component_coverage.update(_AO_COMPONENTS[judgement.ao])
        if component_coverage != Counter(("AO1", "AO2", "AO3")):
            issues.append(
                "AO coverage must expand to exactly AO1, AO2, and AO3 with no "
                "overlap or omission."
            )

        source_allocation = _source_ao_allocation(source_pack)
        if source_allocation is not None:
            recommended_allocation = {
                judgement.ao: judgement.max_mark
                for judgement in rubric.ao_judgements
            }
            if (
                len(recommended_allocation) != len(rubric.ao_judgements)
                or recommended_allocation != source_allocation
            ):
                issues.append(
                    "The scoring judgements do not preserve the explicit source AO "
                    "allocation and component maxima."
                )

        for judgement in rubric.ao_judgements:
            if judgement.mark > judgement.max_mark:
                issues.append(
                    f"{judgement.ao} mark is outside its declared mark range."
                )
            for quote in judgement.student_evidence_quotes:
                if quote not in essay_text:
                    issues.append(
                        f"{judgement.ao} student quote is not an exact essay substring."
                    )

        for quote in evidence.student_quotes:
            if quote not in essay_text:
                issues.append(
                    "Evidence-pass student quote is not an exact essay substring."
                )

        awarded_sum = sum(judgement.mark for judgement in rubric.ao_judgements)
        maximum_sum = sum(judgement.max_mark for judgement in rubric.ao_judgements)
        if awarded_sum != rubric.overall.awarded:
            issues.append("AO marks do not sum to the overall awarded mark.")
        if maximum_sum != rubric.overall.max_mark:
            issues.append("AO maximum marks do not sum to the overall maximum.")
        if rubric.overall.awarded > rubric.overall.max_mark:
            issues.append("The overall awarded mark exceeds its declared maximum.")
        if rubric.overall.max_mark != source_pack.max_mark:
            issues.append("The rubric maximum does not match the resolved source maximum.")
        if rubric.overall.awarded > source_pack.max_mark:
            issues.append("The recommended mark exceeds the resolved source maximum.")

        source_rubric = _normalise_reference(
            " ".join(
                (
                    source_pack.generic_mark_scheme_text,
                    source_pack.mark_scheme_text,
                    source_pack.indicative_content,
                    source_pack.guidance,
                )
            )
        )
        for judgement in rubric.ao_judgements:
            for reference in judgement.rubric_references:
                excerpt = _reference_excerpt(reference)
                if not excerpt or excerpt not in source_rubric:
                    issues.append(
                        f"{judgement.ao} rubric reference is not grounded in the "
                        "resolved mark scheme."
                    )

        if not review.is_consistent:
            if review.issues:
                issues.extend(review.issues)
            else:
                issues.append("The model review reported an inconsistency.")
        elif review.issues:
            issues.append(
                "The model review claimed consistency while also reporting issues."
            )
            issues.extend(review.issues)
        return issues


__all__ = [
    "MAX_ESSAY_CHARS",
    "MIN_ESSAY_CHARS",
    "GradingInputError",
    "GradingModelOutputError",
    "GradingService",
    "StructuredModelClient",
]
