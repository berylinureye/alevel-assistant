"""Exact identifiers for Cambridge 9708 papers and questions."""

from dataclasses import dataclass
import re


_PAPER_CODE_PATTERN = re.compile(
    r"^(?P<subject>[0-9]{4})/"
    r"(?P<paper>[1-9])(?P<variant>[1-9])/"
    r"(?P<session>M/J|O/N|F/M)/"
    r"(?P<year>[0-9]{2})$"
)
_SESSION_CODES = {"M/J": "s", "O/N": "w", "F/M": "m"}
_QUESTION_NUMBER_PATTERN = re.compile(
    r"^(?P<number>[1-9][0-9]*)(?:\((?P<parenthesised>[a-z])\)|(?P<compact>[a-z]))?$"
)


@dataclass(frozen=True)
class PaperCode:
    """An immutable Cambridge paper identifier."""

    subject: str
    year: int
    session: str
    paper: int
    variant: int

    @classmethod
    def parse(cls, value: str) -> "PaperCode":
        """Parse a Cambridge slash code for the Economics subject."""

        if not isinstance(value, str):
            raise ValueError("Paper code must be a string")

        match = _PAPER_CODE_PATTERN.fullmatch(value)
        if match is None:
            raise ValueError(
                "Invalid paper code. Expected Cambridge paper code "
                "'9708/22/M/J/24'"
            )

        subject = match.group("subject")
        if subject != "9708":
            raise ValueError(
                "The Economics package supports only Cambridge subject 9708; "
                f"received {subject}"
            )

        return cls(
            subject=subject,
            year=2000 + int(match.group("year")),
            session=_SESSION_CODES[match.group("session")],
            paper=int(match.group("paper")),
            variant=int(match.group("variant")),
        )

    @property
    def canonical(self) -> str:
        """Return the deterministic Cambridge filename stem."""

        return (
            f"{self.subject}_{self.session}{self.year % 100:02d}_"
            f"{self.paper}{self.variant}"
        )


@dataclass(frozen=True)
class QuestionNumber:
    """An immutable full question number, including any lettered subpart."""

    canonical: str

    @classmethod
    def parse(cls, value: str) -> "QuestionNumber":
        """Parse and canonicalise a question number such as ``2(a)`` or ``2a``."""

        if not isinstance(value, str):
            raise ValueError("Question number must be a string")

        match = _QUESTION_NUMBER_PATTERN.fullmatch(value)
        if match is None:
            raise ValueError(
                "Invalid question number. Expected a value such as '2' or '2(a)'"
            )

        number = match.group("number")
        subpart = match.group("parenthesised") or match.group("compact")
        canonical = f"{number}({subpart})" if subpart else number
        return cls(canonical=canonical)
