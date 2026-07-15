"""Fixed-source configuration for the isolated Economics paper corpus."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from economics.domain.papers import PaperCode


SUBJECT_CODE = "9708"
SOURCE_BASE_URL = "https://cie.fraft.cn"
PDF_URL_TEMPLATE = SOURCE_BASE_URL + "/obj/Common/Fetch/redir/{filename}"
DEFAULT_SESSIONS = ("s", "w", "m")
DEFAULT_PAPERS = (1, 2, 3, 4)
DEFAULT_VARIANTS = (1, 2, 3)
DEFAULT_TYPES = ("qp", "ms")
DEFAULT_DOWNLOAD_ROOT = Path(__file__).resolve().parents[1] / "data" / "papers"


@dataclass(frozen=True)
class PaperCandidate:
    """One strictly generated 9708 PDF candidate at the fixed source."""

    year: int
    session: str
    paper: int
    variant: int
    file_type: str
    subject: str = field(default=SUBJECT_CODE, init=False)

    def __post_init__(self) -> None:
        if type(self.year) is not int or not 2000 <= self.year <= 2099:
            raise ValueError("Invalid candidate year")
        if self.session not in DEFAULT_SESSIONS:
            raise ValueError("Invalid candidate session")
        if type(self.paper) is not int or self.paper not in DEFAULT_PAPERS:
            raise ValueError("Invalid candidate paper")
        if type(self.variant) is not int or self.variant not in DEFAULT_VARIANTS:
            raise ValueError("Invalid candidate variant")
        if self.file_type not in DEFAULT_TYPES:
            raise ValueError("Invalid candidate file type")

    @property
    def filename(self) -> str:
        return (
            f"{self.subject}_{self.session}{self.year % 100:02d}_"
            f"{self.file_type}_{self.paper}{self.variant}.pdf"
        )

    @property
    def url(self) -> str:
        return PDF_URL_TEMPLATE.format(filename=self.filename)

    @property
    def paper_code(self) -> PaperCode:
        return PaperCode(
            subject=self.subject,
            year=self.year,
            session=self.session,
            paper=self.paper,
            variant=self.variant,
        )

    def local_path(self, root: Path) -> Path:
        return Path(root) / self.subject / str(self.year) / self.filename
