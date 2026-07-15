"""Build deterministic QP/MS pairs from the local Economics corpus."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
from pathlib import Path
import re

from economics.domain.papers import PaperCode


log = logging.getLogger(__name__)
_ASSET_PATTERN = re.compile(
    r"^9708_(?P<session>[swm])(?P<year>[0-9]{2})_"
    r"(?P<file_type>qp|ms)_(?P<paper>[1-4])(?P<variant>[1-3])\.pdf$"
)


@dataclass(frozen=True)
class PaperAsset:
    """A locally verified question paper and mark-scheme pair."""

    paper_code: PaperCode
    qp_path: Path
    ms_path: Path
    qp_sha256: str
    ms_sha256: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_pdf(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def build_manifest(root: Path) -> list[PaperAsset]:
    """Return only complete, valid QP/MS pairs found below ``root``."""

    corpus_root = Path(root)
    grouped: dict[str, dict[str, Path | PaperCode]] = {}

    if not corpus_root.exists():
        return []

    for path in sorted(corpus_root.rglob("*.pdf")):
        match = _ASSET_PATTERN.fullmatch(path.name)
        if match is None:
            continue
        if not _is_pdf(path):
            log.warning("Ignoring invalid PDF asset: %s", path)
            continue

        code = PaperCode(
            subject="9708",
            year=2000 + int(match.group("year")),
            session=match.group("session"),
            paper=int(match.group("paper")),
            variant=int(match.group("variant")),
        )
        row = grouped.setdefault(code.canonical, {"paper_code": code})
        file_type = match.group("file_type")
        if file_type in row:
            log.warning("Ignoring duplicate %s asset for %s: %s", file_type, code.canonical, path)
            continue
        row[file_type] = path

    manifest: list[PaperAsset] = []
    for canonical in sorted(grouped):
        row = grouped[canonical]
        qp_path = row.get("qp")
        ms_path = row.get("ms")
        if not isinstance(qp_path, Path) or not isinstance(ms_path, Path):
            missing = "qp" if not isinstance(qp_path, Path) else "ms"
            log.warning("Excluding %s from manifest: missing %s", canonical, missing)
            continue

        manifest.append(
            PaperAsset(
                paper_code=row["paper_code"],  # type: ignore[arg-type]
                qp_path=qp_path,
                ms_path=ms_path,
                qp_sha256=_sha256(qp_path),
                ms_sha256=_sha256(ms_path),
            )
        )

    return manifest
