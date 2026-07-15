from dataclasses import FrozenInstanceError

import pytest

from economics.domain.papers import PaperCode, QuestionNumber


def test_parses_cambridge_paper_code():
    code = PaperCode.parse("9708/22/M/J/24")
    assert code.subject == "9708"
    assert code.year == 2024
    assert code.session == "s"
    assert code.paper == 2
    assert code.variant == 2
    assert code.canonical == "9708_s24_22"


def test_preserves_question_subparts():
    assert QuestionNumber.parse("2(a)").canonical == "2(a)"
    assert QuestionNumber.parse("2b").canonical == "2(b)"
    assert QuestionNumber.parse("2(a)") != QuestionNumber.parse("2(b)")


@pytest.mark.parametrize(
    ("source", "session", "canonical"),
    [
        ("9708/22/M/J/24", "s", "9708_s24_22"),
        ("9708/22/O/N/24", "w", "9708_w24_22"),
        ("9708/22/F/M/24", "m", "9708_m24_22"),
    ],
)
def test_normalises_cambridge_sessions(source, session, canonical):
    code = PaperCode.parse(source)

    assert code.session == session
    assert code.canonical == canonical


def test_rejects_non_economics_subject():
    with pytest.raises(ValueError, match="only Cambridge subject 9708"):
        PaperCode.parse("9709/22/M/J/24")


@pytest.mark.parametrize(
    "value",
    [
        "9708_s24_22",
        "9708/22/MJ/24",
        "9708/2/M/J/24",
        "9708/22/M/J/2024",
    ],
)
def test_rejects_malformed_cambridge_paper_codes(value):
    with pytest.raises(ValueError, match="Expected Cambridge paper code"):
        PaperCode.parse(value)


def test_identifier_models_are_immutable():
    paper_code = PaperCode.parse("9708/22/M/J/24")
    question_number = QuestionNumber.parse("2(a)")

    with pytest.raises(FrozenInstanceError):
        paper_code.paper = 3
    with pytest.raises(FrozenInstanceError):
        question_number.canonical = "2(b)"


def test_direct_question_numbers_preserve_subpart_identity():
    assert QuestionNumber("2(a)") != QuestionNumber("2(b)")


def test_rejects_non_ascii_digits_in_paper_code():
    with pytest.raises(ValueError, match="Expected Cambridge paper code"):
        PaperCode.parse("9708/22/M/J/٢٤")


def test_rejects_non_ascii_digits_in_question_number():
    with pytest.raises(ValueError, match="Invalid question number"):
        QuestionNumber.parse("2٢(a)")
