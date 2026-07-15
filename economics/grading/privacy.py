"""Shared privacy checks for model-authored grading content."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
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
_SubstringAutomaton = tuple[list[dict[str, int]], list[int], list[int]]


def normalise_private_text(value: str) -> str:
    """Return a case- and whitespace-insensitive representation of private text."""

    normalised = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", "", normalised)


def _normalise_span_text(value: str) -> str:
    """Normalise while retaining a boundary between authored words."""

    normalised = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", " ", normalised)


def _normalise_compositional_text(value: str) -> str:
    """Normalise code points independently so field boundaries cannot alter them."""

    normalised = "".join(
        unicodedata.normalize("NFKD", character).casefold()
        for character in value
    )
    return re.sub(r"\s+", "", normalised)


def _normalise_compositional_span_text(value: str) -> str:
    """Return the compositional view with authored word boundaries retained."""

    normalised = "".join(
        unicodedata.normalize("NFKD", character).casefold()
        for character in value
    )
    return re.sub(r"\s+", " ", normalised)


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

    return reconstructs_complete_essay_from_values(
        essay_text,
        (
            value
            for output in outputs
            for value in iter_private_content_strings(output)
        ),
    )


def reconstructs_complete_essay_from_values(
    essay_text: str,
    values: Iterable[str],
) -> bool:
    """Return whether arbitrary persisted free-text values reconstruct an essay."""

    value_tuple = tuple(values)
    standard_view = (
        normalise_private_text(essay_text),
        tuple(normalise_private_text(value) for value in value_tuple),
        tuple(_normalise_span_text(value) for value in value_tuple),
    )
    compositional_view = (
        _normalise_compositional_text(essay_text),
        tuple(_normalise_compositional_text(value) for value in value_tuple),
        tuple(_normalise_compositional_span_text(value) for value in value_tuple),
    )

    if _reconstructs_normalised_essay(
        standard_view[0],
        standard_view[1],
        standard_view[2],
    ):
        return True
    return compositional_view != standard_view and _reconstructs_normalised_essay(
        compositional_view[0],
        compositional_view[1],
        compositional_view[2],
    )


def _reconstructs_normalised_essay(
    essay: str,
    normalised_values: tuple[str, ...],
    span_values: tuple[str, ...],
) -> bool:
    if not essay:
        return False

    shards: list[str] = []
    substring_automaton: _SubstringAutomaton | None = None
    for value, span_value in zip(normalised_values, span_values):
        if not value:
            continue

        # A complete essay remains private when surrounded by arbitrary prose.
        if essay in value:
            return True
        if value in essay:
            shards.append(value)
            continue

        if substring_automaton is None:
            substring_automaton = _build_substring_automaton(essay[::-1])
        shards.extend(
            _iter_embedded_essay_spans(span_value, substring_automaton)
        )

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


def _build_substring_automaton(
    value: str,
) -> _SubstringAutomaton:
    """Build a linear-size automaton for exactly ``value`` substrings."""

    transitions: list[dict[str, int]] = [{}]
    suffix_links = [-1]
    maximum_lengths = [0]
    last = 0
    for character in value:
        current = len(transitions)
        transitions.append({})
        suffix_links.append(0)
        maximum_lengths.append(maximum_lengths[last] + 1)

        predecessor = last
        while (
            predecessor >= 0
            and character not in transitions[predecessor]
        ):
            transitions[predecessor][character] = current
            predecessor = suffix_links[predecessor]

        if predecessor < 0:
            suffix_links[current] = 0
        else:
            target = transitions[predecessor][character]
            if maximum_lengths[predecessor] + 1 == maximum_lengths[target]:
                suffix_links[current] = target
            else:
                clone = len(transitions)
                transitions.append(transitions[target].copy())
                suffix_links.append(suffix_links[target])
                maximum_lengths.append(maximum_lengths[predecessor] + 1)
                while (
                    predecessor >= 0
                    and transitions[predecessor].get(character) == target
                ):
                    transitions[predecessor][character] = clone
                    predecessor = suffix_links[predecessor]
                suffix_links[target] = clone
                suffix_links[current] = clone
        last = current
    return transitions, suffix_links, maximum_lengths


def _iter_embedded_essay_spans(
    value: str,
    substring_automaton: _SubstringAutomaton,
) -> Iterator[str]:
    """Yield components of the union of every eligible embedded essay match.

    Character and internal-edge intervals are unioned independently, so overlapping
    candidates remain visible without giving any authored position extra capacity.
    """

    transitions, suffix_links, maximum_lengths = substring_automaton
    longest_prefix_matches = [0] * len(value)
    state = 0
    matched_length = 0
    for reversed_index, character in enumerate(reversed(value)):
        while state and character not in transitions[state]:
            state = suffix_links[state]
            matched_length = min(matched_length, maximum_lengths[state])
        next_state = transitions[state].get(character)
        if next_state is None:
            state = 0
            matched_length = 0
        else:
            state = next_state
            matched_length += 1
        original_index = len(value) - reversed_index - 1
        longest_prefix_matches[original_index] = matched_length

    character_deltas = [0] * (len(value) + 1)
    edge_deltas = [0] * len(value)
    for index, match_length in enumerate(longest_prefix_matches):
        eligible_lengths: list[int] = []
        # Longer matches carry enough adjacency to identify them inside prose.
        if match_length >= 4:
            eligible_lengths.append(match_length)

        # A longest short match can have an ineligible end while one of its
        # prefixes is a complete authored token, so check each bounded prefix.
        start_is_token_boundary = (
            index == 0 or not value[index - 1].isalnum()
        )
        if start_is_token_boundary:
            for short_length in range(1, min(3, match_length) + 1):
                end = index + short_length
                if end == len(value) or not value[end].isalnum():
                    eligible_lengths.append(short_length)

        for eligible_length in eligible_lengths:
            end = index + eligible_length
            character_deltas[index] += 1
            character_deltas[end] -= 1
            if eligible_length > 1:
                edge_deltas[index] += 1
                edge_deltas[end - 1] -= 1

    active_characters = [False] * len(value)
    coverage = 0
    for index in range(len(value)):
        coverage += character_deltas[index]
        active_characters[index] = coverage > 0

    active_edges = [False] * max(0, len(value) - 1)
    coverage = 0
    for index in range(len(active_edges)):
        coverage += edge_deltas[index]
        active_edges[index] = coverage > 0

    index = 0
    while index < len(value):
        if not active_characters[index]:
            index += 1
            continue

        start = index
        while (
            index < len(active_edges)
            and active_edges[index]
            and active_characters[index + 1]
        ):
            index += 1
        yield value[start : index + 1]
        index += 1


__all__ = [
    "PrivateContentOutput",
    "iter_private_content_strings",
    "normalise_private_text",
    "reconstructs_complete_essay",
    "reconstructs_complete_essay_from_values",
]
