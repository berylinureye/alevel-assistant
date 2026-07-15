"""Build deterministic QP/MS pairs from the local Economics corpus."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import logging
from pathlib import Path
import re
import stat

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


def _is_real_directory(path: Path) -> bool:
    """Return true only for an actual directory, never a symlink to one."""

    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _is_safe_regular_asset(
    corpus_root: Path,
    path: Path,
    relative: Path,
) -> bool:
    """Reject symlinks and special files before any asset content is opened."""

    parent = corpus_root
    if not _is_real_directory(parent):
        return False
    for component in relative.parts[:-1]:
        parent = parent / component
        if not _is_real_directory(parent):
            return False

    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def build_manifest(root: Path) -> list[PaperAsset]:
    """Return only complete, valid QP/MS pairs found below ``root``."""

    corpus_root = Path(root)
    grouped: dict[str, dict[str, list[tuple[Path, bool]]]] = {}
    paper_codes: dict[str, PaperCode] = {}

    if not _is_real_directory(corpus_root):
        log.warning("Ignoring unsafe or missing corpus root: %s", corpus_root)
        return []

    for path in sorted(corpus_root.rglob("*.pdf")):
        match = _ASSET_PATTERN.fullmatch(path.name)
        if match is None:
            continue

        code = PaperCode(
            subject="9708",
            year=2000 + int(match.group("year")),
            session=match.group("session"),
            paper=int(match.group("paper")),
            variant=int(match.group("variant")),
        )
        file_type = match.group("file_type")
        try:
            relative = path.relative_to(corpus_root)
        except ValueError:
            relative = Path()
        expected_directory = ("9708", str(code.year))
        exact_layout = (
            len(relative.parts) == 3
            and relative.parts[:2] == expected_directory
            and relative.name == path.name
        )
        if not exact_layout:
            log.warning("Ignoring non-canonical corpus path: %s", path)

        safe_pdf = False
        if exact_layout:
            if not _is_safe_regular_asset(corpus_root, path, relative):
                log.warning("Ignoring unsafe non-regular PDF asset: %s", path)
            elif not _is_pdf(path):
                log.warning("Ignoring invalid PDF asset: %s", path)
            else:
                safe_pdf = True

        row = grouped.setdefault(code.canonical, {"qp": [], "ms": []})
        row[file_type].append((path, safe_pdf))
        paper_codes[code.canonical] = code

    manifest: list[PaperAsset] = []
    for canonical in sorted(grouped):
        row = grouped[canonical]
        qp_assets = row["qp"]
        ms_assets = row["ms"]
        directories = {path.parent for path, _exact in qp_assets + ms_assets}
        if len(qp_assets) > 1 or len(ms_assets) > 1 or len(directories) > 1:
            log.warning("Excluding ambiguous duplicate group: %s", canonical)
            continue

        qp_paths = [path for path, exact in qp_assets if exact]
        ms_paths = [path for path, exact in ms_assets if exact]
        if len(qp_paths) != 1 or len(ms_paths) != 1:
            missing = "qp" if not qp_paths else "ms"
            log.warning("Excluding %s from manifest: missing %s", canonical, missing)
            continue
        qp_path = qp_paths[0]
        ms_path = ms_paths[0]
        qp_relative = qp_path.relative_to(corpus_root)
        ms_relative = ms_path.relative_to(corpus_root)
        if not _is_safe_regular_asset(
            corpus_root, qp_path, qp_relative
        ) or not _is_safe_regular_asset(corpus_root, ms_path, ms_relative):
            log.warning("Excluding unsafe asset group: %s", canonical)
            continue

        manifest.append(
            PaperAsset(
                paper_code=paper_codes[canonical],
                qp_path=qp_path,
                ms_path=ms_path,
                qp_sha256=_sha256(qp_path),
                ms_sha256=_sha256(ms_path),
            )
        )

    return manifest
