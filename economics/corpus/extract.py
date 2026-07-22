"""Offline, Economics-aware extraction of exact 9708 question source blocks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Mapping, Sequence, Union

import pymupdf


PARSER_VERSION = "economics-source-v5"

_FULL_SUBPART_HEADER = re.compile(
    r"^(?P<number>[1-9][0-9]*)\s*\(\s*(?P<part>[a-z])\s*\)\s*$",
    re.IGNORECASE,
)
_SPLIT_SUBPART_HEADER = re.compile(
    r"^\(\s*(?P<part>[a-z])\s*\)(?P<tail>.*)$",
    re.IGNORECASE,
)
_MAIN_HEADER = re.compile(r"^(?P<number>[1-9][0-9]*)$")
_QUESTION_START = re.compile(
    r"^(?:analyse|assess|calculate|comment|compare|consider|define|describe|"
    r"discuss|distinguish|evaluate|examine|explain|identify|outline|state|"
    r"using|with reference)\b",
    re.IGNORECASE,
)
_PROSE_WORD = re.compile(r"[A-Za-z][A-Za-z'-]*")
_PAPER_CODE_LINE = re.compile(r"^[0-9]{4}/[0-9]{2}(?:/[A-Z]/[A-Z]/[0-9]{2})?$")
_MAX_MARK = re.compile(r"\[\s*(?P<mark>[1-9][0-9]?)\s*\]")
_MARK_SCHEME_MAX_MARK = re.compile(
    r"(?:^|\n)\s*(?:Marks?\s*)?(?P<mark>[1-9][0-9]?)\s*(?:\n|$)",
    re.IGNORECASE,
)
_GENERIC_MARKER = re.compile(r"\b(?:AO[123]|Level(?:\s+[0-9]+)?)\b", re.IGNORECASE)
_GENERIC_MARKER_FAMILY = re.compile(r"\b(AO[123]|Level)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ExtractedBlock:
    """One extracted block with ordered, 1-based source page references."""

    text: str
    pages: tuple[int, ...]

    def __post_init__(self) -> None:
        if type(self.text) is not str or not self.text.strip():
            raise ValueError("block text must be a non-empty string")
        if (
            type(self.pages) is not tuple
            or not self.pages
            or any(type(page) is not int or page < 1 for page in self.pages)
            or tuple(sorted(set(self.pages))) != self.pages
        ):
            raise ValueError("block pages must be sorted unique 1-based integers")


@dataclass
class _BlockBuilder:
    fragments: list[str] = field(default_factory=list)
    fragment_pages: list[int] = field(default_factory=list)

    def append(self, line: str, page_number: int) -> None:
        cleaned = line.strip()
        if not cleaned:
            return
        self.fragments.append(cleaned)
        self.fragment_pages.append(page_number)

    def build(self, *, through_last_mark: bool = False) -> ExtractedBlock:
        fragments = list(self.fragments)
        fragment_pages = list(self.fragment_pages)
        if through_last_mark:
            last_mark_fragment: int | None = None
            last_mark_end: int | None = None
            for position, fragment in enumerate(fragments):
                matches = tuple(_MAX_MARK.finditer(fragment))
                if matches:
                    last_mark_fragment = position
                    last_mark_end = matches[-1].end()
            if last_mark_fragment is not None and last_mark_end is not None:
                fragments = fragments[: last_mark_fragment + 1]
                fragment_pages = fragment_pages[: last_mark_fragment + 1]
                fragments[-1] = fragments[-1][:last_mark_end].rstrip()
        return ExtractedBlock(
            text="\n".join(fragments).strip(),
            pages=tuple(sorted(set(fragment_pages))),
        )


PageTexts = Union[Mapping[int, str], Sequence[str]]


def _normalise_pages(pages: PageTexts) -> tuple[tuple[int, str], ...]:
    if isinstance(pages, Mapping):
        items = tuple(pages.items())
    elif isinstance(pages, Sequence) and not isinstance(pages, (str, bytes)):
        items = tuple(enumerate(pages, start=1))
    else:
        raise ValueError("pages must be a page-number mapping or text sequence")

    normalised: list[tuple[int, str]] = []
    seen: set[int] = set()
    for page_number, text in items:
        if type(page_number) is not int or page_number < 1 or page_number in seen:
            raise ValueError("page numbers must be unique positive 1-based integers")
        if type(text) is not str:
            raise ValueError("page text must be a string")
        seen.add(page_number)
        normalised.append((page_number, text))
    return tuple(sorted(normalised))


def _non_empty_lines(text: str) -> list[str]:
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    return [line.strip() for line in normalised.split("\n") if line.strip()]


def _next_line(lines: list[str], position: int) -> str | None:
    return lines[position + 1] if position + 1 < len(lines) else None


def _is_standalone_question_header(
    lines: list[str], position: int, *, mark_scheme: bool
) -> bool:
    line = lines[position]
    header = _MAIN_HEADER.fullmatch(line)
    following = _next_line(lines, position)
    if header is None or following is None:
        return False
    if _PAPER_CODE_LINE.fullmatch(following) is not None:
        return False
    if not mark_scheme and _SPLIT_SUBPART_HEADER.fullmatch(following) is not None:
        return True
    if len(_PROSE_WORD.findall(following)) < 2:
        return False
    if mark_scheme:
        table_labels = {item.lower() for item in lines[:position]}
        if not {"question", "answer", "marks"}.issubset(table_labels):
            return False
        for earlier in range(position):
            earlier_following = _next_line(lines, earlier)
            if (
                _MAIN_HEADER.fullmatch(lines[earlier]) is not None
                and earlier_following is not None
                and len(_PROSE_WORD.findall(earlier_following)) >= 2
            ):
                return False
        return True
    return True


def _page_has_question_header(
    lines: list[str],
    *,
    mark_scheme: bool,
    current_main: str | None,
) -> bool:
    for position, line in enumerate(lines):
        if _FULL_SUBPART_HEADER.fullmatch(line) is not None:
            return True
        if mark_scheme:
            continue
        if _is_standalone_question_header(
            lines, position, mark_scheme=mark_scheme
        ):
            return True
        if (
            current_main is not None
            and _SPLIT_SUBPART_HEADER.fullmatch(line) is not None
        ):
            return True
    return False


def _parse_pages(pages: PageTexts, *, mark_scheme: bool) -> dict[str, ExtractedBlock]:
    builders: dict[str, _BlockBuilder] = {}
    current_key: str | None = None
    current_main: str | None = None
    pending_main_line: str | None = None

    for page_number, page_text in _normalise_pages(pages):
        lines = _non_empty_lines(page_text)
        if _page_has_question_header(
            lines,
            mark_scheme=mark_scheme,
            current_main=current_main,
        ):
            current_key = None
            pending_main_line = None
        for position, line in enumerate(lines):
            full_header = _FULL_SUBPART_HEADER.fullmatch(line)
            if full_header is not None:
                current_main = str(int(full_header.group("number")))
                part = full_header.group("part").lower()
                current_key = f"{current_main}({part})"
                pending_main_line = None
                builders.setdefault(current_key, _BlockBuilder()).append(
                    line, page_number
                )
                continue

            main_header = _MAIN_HEADER.fullmatch(line)
            if main_header is not None:
                if _is_standalone_question_header(
                    lines, position, mark_scheme=mark_scheme
                ):
                    number = str(int(main_header.group("number")))
                    current_main = number
                    current_key = number
                    pending_main_line = None
                    builders.setdefault(current_key, _BlockBuilder()).append(
                        line, page_number
                    )
                    continue

            if not mark_scheme:
                split_header = _SPLIT_SUBPART_HEADER.fullmatch(line)
                if split_header is not None and current_main is not None:
                    builders.pop(current_main, None)
                    part = split_header.group("part").lower()
                    current_key = f"{current_main}({part})"
                    builder = builders.setdefault(current_key, _BlockBuilder())
                    if pending_main_line is not None:
                        builder.append(pending_main_line, page_number)
                    builder.append(line, page_number)
                    pending_main_line = None
                    continue

            if current_key is not None:
                builders.setdefault(current_key, _BlockBuilder()).append(
                    line, page_number
                )

    blocks: dict[str, ExtractedBlock] = {}
    for key in sorted(builders, key=_question_sort_key):
        if not builders[key].fragments:
            continue
        block = builders[key].build(through_last_mark=not mark_scheme)
        blocks[key] = block
    return blocks


def _question_sort_key(canonical: str) -> tuple[int, str]:
    match = re.fullmatch(
        r"(?P<number>[1-9][0-9]*)(?:\((?P<part>[a-z])\))?",
        canonical,
    )
    if match is None:
        return (10**9, canonical)
    return (int(match.group("number")), match.group("part") or "")


def extract_question_blocks_by_page(pages: PageTexts) -> dict[str, ExtractedBlock]:
    """Extract QP blocks while retaining ordered 1-based page references."""

    return _parse_pages(pages, mark_scheme=False)


def extract_mark_scheme_blocks_by_page(pages: PageTexts) -> dict[str, ExtractedBlock]:
    """Extract MS blocks and append repeated question fragments across pages."""

    return _parse_pages(pages, mark_scheme=True)


def extract_question_blocks(text: str) -> dict[str, str]:
    """Extract full Economics question numbers from plain QP text."""

    if type(text) is not str:
        raise ValueError("question paper text must be a string")
    return {
        key: block.text
        for key, block in extract_question_blocks_by_page({1: text}).items()
    }


def extract_mark_scheme_blocks(text: str) -> dict[str, str]:
    """Extract full Economics question numbers from plain mark-scheme text."""

    if type(text) is not str:
        raise ValueError("mark scheme text must be a string")
    return {
        key: block.text
        for key, block in extract_mark_scheme_blocks_by_page({1: text}).items()
    }


def extract_pdf_pages(path: Path) -> dict[int, str]:
    """Read PDF text offline with PyMuPDF and return 1-based page text."""

    pdf_path = Path(path)
    # Official API: https://pymupdf.readthedocs.io/en/latest/tutorial.html#opening-a-document
    with pymupdf.open(pdf_path) as document:
        if not document.is_pdf:
            raise ValueError(f"Source is not a PDF: {pdf_path}")
        return {
            page_number: page.get_text("text")
            for page_number, page in enumerate(document, start=1)
        }


def extract_pdf_pages_from_bytes(data: bytes) -> dict[int, str]:
    """Extract pages from one validated in-memory PDF snapshot."""

    if type(data) is not bytes or not data:
        raise ValueError("PDF snapshot must be non-empty bytes")
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if not document.is_pdf:
            raise ValueError("Source snapshot is not a PDF")
        return {
            page_number: page.get_text("text")
            for page_number, page in enumerate(document, start=1)
        }


def extract_generic_mark_scheme_text(pages: PageTexts) -> str:
    """Retain the generic preamble without mixing later question allocations."""

    prefix: list[str] = []
    marker_lines: list[str] = []
    found_question = False
    for _page_number, page_text in _normalise_pages(pages):
        for line in _non_empty_lines(page_text):
            if _FULL_SUBPART_HEADER.fullmatch(line) is not None:
                found_question = True
            elif not found_question:
                prefix.append(line)
            elif _GENERIC_MARKER.search(line) is not None:
                marker_lines.append(line)

    retained = list(prefix)
    seen_families = {
        match.group(1).upper()
        for line in retained
        for match in _GENERIC_MARKER_FAMILY.finditer(line)
    }
    for line in marker_lines:
        line_families = {
            match.group(1).upper()
            for match in _GENERIC_MARKER_FAMILY.finditer(line)
        }
        if line_families - seen_families:
            if line not in retained:
                retained.append(line)
            seen_families.update(line_families)
    return "\n".join(retained).strip()


def extract_mark_scheme_sections(text: str) -> tuple[str, str]:
    """Split a question block into indicative-content and guidance evidence."""

    indicative: list[str] = []
    guidance: list[str] = []
    target: list[str] | None = None
    for line in _non_empty_lines(text):
        label = re.sub(r"\s+", " ", line).strip().lower().rstrip(":")
        if label == "indicative content":
            target = indicative
            continue
        if label in {"guidance", "additional guidance"}:
            target = guidance
            continue
        if _FULL_SUBPART_HEADER.fullmatch(line) is not None:
            target = None
            continue
        if target is not None:
            target.append(line)
    return "\n".join(indicative).strip(), "\n".join(guidance).strip()


def extract_max_mark(question_text: str, mark_scheme_text: str = "") -> int | None:
    """Prefer the QP bracketed maximum, falling back to an MS marks line."""

    qp_match = _MAX_MARK.search(question_text)
    if qp_match is not None:
        return int(qp_match.group("mark"))
    ms_marks = [
        int(match.group("mark"))
        for match in _MARK_SCHEME_MAX_MARK.finditer(mark_scheme_text)
    ]
    return max(ms_marks) if ms_marks else None
