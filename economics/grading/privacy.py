"""Shared privacy checks for model-authored grading content."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
import re
from typing import Union
import unicodedata

from .models import EssayGrade, EvidenceOutput, ReviewOutput, RubricOutput


PrivateContentOutput = Union[
    EvidenceOutput,
    RubricOutput,
    ReviewOutput,
    EssayGrade,
]

_LABEL_BOUNDARY = re.compile(r"(?::|\r?\n)+")


def normalise_private_text(value: str) -> str:
    """Return a case- and whitespace-insensitive representation of private text."""

    normalised = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", "", normalised)


def iter_private_content_strings(output: PrivateContentOutput) -> Iterator[str]:
    """Yield persisted free text while excluding bounded structural labels."""

    if isinstance(output, EvidenceOutput):
        yield from output.claims
        yield from output.analysis_chains
        yield from output.contextual_application
        yield from output.evaluation
        yield from output.judgement
        yield from output.diagram_references
        yield from output.student_quotes
        return
    if isinstance(output, RubricOutput):
        for judgement in output.ao_judgements:
            yield judgement.level
            yield judgement.rationale
            yield from judgement.student_evidence_quotes
            yield from judgement.rubric_references
        yield output.overall.level
        yield from output.strengths
        yield from output.limiting_factors
        yield from output.improvement_actions
        return
    if isinstance(output, ReviewOutput):
        yield from output.issues
        return
    if isinstance(output, EssayGrade):
        yield from iter_private_content_strings(output.evidence)
        yield from iter_private_content_strings(output.rubric)
        yield from iter_private_content_strings(output.review)
        yield output.level
        yield from output.consistency_issues
        yield output.provenance.model_version
        return
    raise TypeError(f"Unsupported grading output type: {type(output).__name__}")


def reconstructs_complete_essay(
    essay_text: str,
    *outputs: PrivateContentOutput,
) -> bool:
    """Return whether combined free-text fragments cover the complete essay."""

    essay = normalise_private_text(essay_text)
    if not essay:
        return False

    shards: list[str] = []
    for output in outputs:
        for value in iter_private_content_strings(output):
            normalised = normalise_private_text(value)
            if not normalised:
                continue
            if normalised in essay:
                shards.append(normalised)
                continue
            for labelled_part in _LABEL_BOUNDARY.split(value):
                part = normalise_private_text(labelled_part)
                if part and part in essay:
                    shards.append(part)

    if not shards:
        return False

    essay_characters = Counter(essay)
    shard_characters = Counter(
        character for shard in shards for character in shard
    )
    if essay_characters - shard_characters:
        return False

    essay_bigrams = Counter(
        essay[index : index + 2] for index in range(len(essay) - 1)
    )
    shard_bigrams = Counter(
        shard[index : index + 2]
        for shard in shards
        for index in range(len(shard) - 1)
    )
    missing_adjacencies = sum((essay_bigrams - shard_bigrams).values())
    return missing_adjacencies <= len(shards) - 1


__all__ = [
    "PrivateContentOutput",
    "iter_private_content_strings",
    "normalise_private_text",
    "reconstructs_complete_essay",
]
