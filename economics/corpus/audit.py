"""Read-only quality audit for the local Economics paper corpus and index."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from typing import Sequence
from urllib.parse import quote

from economics.corpus.config import DEFAULT_DOWNLOAD_ROOT


_ASSET_PATTERN = re.compile(
    r"^9708_(?P<session>[swm])(?P<year>[0-9]{2})_"
    r"(?P<file_type>qp|ms)_(?P<paper>[1-4])(?P<variant>[1-3])\.pdf$"
)
_TABLE = "economics_question_source_packs"
_DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "economics.sqlite3"


@dataclass(frozen=True)
class CorpusAuditReport:
    """Deterministic local coverage metrics; creating one never downloads data."""

    local_candidate_count: int
    valid_pdf_count: int
    invalid_pdf_count: int
    question_paper_count: int
    mark_scheme_count: int
    qp_ms_pair_count: int
    missing_assets: tuple[tuple[str, str], ...]
    source_pack_count: int
    indexed_pair_count: int
    extraction_pair_coverage: float
    complete_source_pack_count: int
    packs_with_max_mark_count: int
    verified_source_pack_count: int
    unverified_source_pack_count: int
    rejected_source_pack_count: int
    duplicate_full_question_ids: tuple[str, ...]
    checksum_conflicts: tuple[str, ...]
    stale_indexed_papers: tuple[str, ...]
    orphan_indexed_papers: tuple[str, ...]
    index_status: str

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-ready representation for CLI/API reporting."""

        return asdict(self)


@dataclass(frozen=True)
class _LocalAsset:
    sha256: str


def _is_real_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scan_local_assets(
    corpus_root: Path,
) -> tuple[
    dict[str, dict[str, _LocalAsset]],
    int,
    int,
]:
    """Inspect only canonical real directories and regular local files."""

    assets: dict[str, dict[str, _LocalAsset]] = {}
    candidate_count = 0
    invalid_count = 0
    root = Path(os.path.abspath(os.fspath(corpus_root)))
    subject_directory = root / "9708"
    if not _is_real_directory(root) or not _is_real_directory(subject_directory):
        return assets, candidate_count, invalid_count

    try:
        year_directories = sorted(subject_directory.iterdir())
    except OSError:
        return assets, candidate_count, invalid_count

    for year_directory in year_directories:
        if (
            not _is_real_directory(year_directory)
            or re.fullmatch(r"20[0-9]{2}", year_directory.name) is None
        ):
            continue
        try:
            paths = sorted(year_directory.iterdir())
        except OSError:
            continue
        for path in paths:
            match = _ASSET_PATTERN.fullmatch(path.name)
            if match is None:
                continue
            expected_year = 2000 + int(match.group("year"))
            if expected_year != int(year_directory.name):
                continue
            canonical = (
                f"9708_{match.group('session')}{match.group('year')}_"
                f"{match.group('paper')}{match.group('variant')}"
            )
            candidate_count += canonical not in assets
            row = assets.setdefault(canonical, {})
            file_type = match.group("file_type")
            if file_type in row:
                invalid_count += 1
                continue
            if not _is_regular_file(path):
                invalid_count += 1
                continue
            try:
                with path.open("rb") as handle:
                    is_pdf = handle.read(5) == b"%PDF-"
                if not is_pdf:
                    invalid_count += 1
                    continue
                row[file_type] = _LocalAsset(sha256=_sha256(path))
            except OSError:
                invalid_count += 1
    return assets, candidate_count, invalid_count


def _empty_index_metrics(status: str = "missing") -> dict[str, object]:
    return {
        "source_pack_count": 0,
        "indexed_papers": set(),
        "complete_source_pack_count": 0,
        "packs_with_max_mark_count": 0,
        "verified_source_pack_count": 0,
        "unverified_source_pack_count": 0,
        "rejected_source_pack_count": 0,
        "duplicate_full_question_ids": (),
        "checksum_conflicts": (),
        "paper_hashes": {},
        "index_status": status,
    }


def _read_index(db_path: Path) -> dict[str, object]:
    path = Path(os.path.abspath(os.fspath(db_path)))
    if not _is_regular_file(path):
        return _empty_index_metrics()

    uri = f"file:{quote(str(path), safe='/')}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            connection.row_factory = sqlite3.Row
            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (_TABLE,),
            ).fetchone()
            if table_exists is None:
                return _empty_index_metrics("missing_table")

            columns = {
                row[1] for row in connection.execute(f"PRAGMA table_info({_TABLE})")
            }
            required = {
                "paper_canonical",
                "question_canonical",
                "question_text",
                "max_mark",
                "mark_scheme_text",
                "qp_sha256",
                "ms_sha256",
                "verification_status",
            }
            if not required.issubset(columns):
                return _empty_index_metrics("invalid_schema")

            rows = connection.execute(
                f"SELECT paper_canonical, question_canonical, question_text, "
                f"max_mark, mark_scheme_text, qp_sha256, ms_sha256, "
                f"verification_status FROM {_TABLE}"
            ).fetchall()
    except sqlite3.Error:
        return _empty_index_metrics("unreadable")

    indexed_papers: set[str] = set()
    identifiers: dict[str, int] = {}
    paper_hashes: dict[str, tuple[set[str], set[str]]] = {}
    status_counts = {"verified": 0, "unverified": 0, "rejected": 0}
    complete_count = 0
    max_mark_count = 0
    for row in rows:
        paper = str(row["paper_canonical"])
        question = str(row["question_canonical"])
        indexed_papers.add(paper)
        identifier = f"{paper}:{question}"
        identifiers[identifier] = identifiers.get(identifier, 0) + 1
        qp_hashes, ms_hashes = paper_hashes.setdefault(paper, (set(), set()))
        qp_hashes.add(str(row["qp_sha256"]))
        ms_hashes.add(str(row["ms_sha256"]))
        status = row["verification_status"]
        if status in status_counts:
            status_counts[status] += 1
        if type(row["max_mark"]) is int and row["max_mark"] > 0:
            max_mark_count += 1
        if (
            isinstance(row["question_text"], str)
            and row["question_text"].strip()
            and isinstance(row["mark_scheme_text"], str)
            and row["mark_scheme_text"].strip()
            and type(row["max_mark"]) is int
            and row["max_mark"] > 0
        ):
            complete_count += 1

    conflicts = tuple(
        sorted(
            paper
            for paper, (qp_hashes, ms_hashes) in paper_hashes.items()
            if len(qp_hashes) > 1 or len(ms_hashes) > 1
        )
    )
    duplicates = tuple(
        sorted(identifier for identifier, count in identifiers.items() if count > 1)
    )
    return {
        "source_pack_count": len(rows),
        "indexed_papers": indexed_papers,
        "complete_source_pack_count": complete_count,
        "packs_with_max_mark_count": max_mark_count,
        "verified_source_pack_count": status_counts["verified"],
        "unverified_source_pack_count": status_counts["unverified"],
        "rejected_source_pack_count": status_counts["rejected"],
        "duplicate_full_question_ids": duplicates,
        "checksum_conflicts": conflicts,
        "paper_hashes": paper_hashes,
        "index_status": "ready",
    }


def audit_corpus(*, corpus_root: Path, db_path: Path) -> CorpusAuditReport:
    """Audit existing local bytes and index rows without network or mutation."""

    assets, candidate_count, invalid_count = _scan_local_assets(corpus_root)
    valid_pdf_count = sum(len(row) for row in assets.values())
    question_paper_count = sum("qp" in row for row in assets.values())
    mark_scheme_count = sum("ms" in row for row in assets.values())
    paired_papers = {
        canonical for canonical, row in assets.items() if {"qp", "ms"} <= row.keys()
    }
    missing_assets = tuple(
        sorted(
            (canonical, missing)
            for canonical, row in assets.items()
            for missing in ("qp", "ms")
            if missing not in row
        )
    )

    index = _read_index(db_path)
    indexed_papers = index["indexed_papers"]
    assert isinstance(indexed_papers, set)
    indexed_pair_count = len(paired_papers.intersection(indexed_papers))
    extraction_coverage = (
        indexed_pair_count / len(paired_papers) if paired_papers else 0.0
    )

    paper_hashes = index["paper_hashes"]
    assert isinstance(paper_hashes, dict)
    stale_papers: list[str] = []
    for paper in sorted(paired_papers.intersection(indexed_papers)):
        qp_hashes, ms_hashes = paper_hashes.get(paper, (set(), set()))
        if (
            assets[paper]["qp"].sha256 not in qp_hashes
            or assets[paper]["ms"].sha256 not in ms_hashes
        ):
            stale_papers.append(paper)

    return CorpusAuditReport(
        local_candidate_count=candidate_count,
        valid_pdf_count=valid_pdf_count,
        invalid_pdf_count=invalid_count,
        question_paper_count=question_paper_count,
        mark_scheme_count=mark_scheme_count,
        qp_ms_pair_count=len(paired_papers),
        missing_assets=missing_assets,
        source_pack_count=int(index["source_pack_count"]),
        indexed_pair_count=indexed_pair_count,
        extraction_pair_coverage=extraction_coverage,
        complete_source_pack_count=int(index["complete_source_pack_count"]),
        packs_with_max_mark_count=int(index["packs_with_max_mark_count"]),
        verified_source_pack_count=int(index["verified_source_pack_count"]),
        unverified_source_pack_count=int(index["unverified_source_pack_count"]),
        rejected_source_pack_count=int(index["rejected_source_pack_count"]),
        duplicate_full_question_ids=tuple(index["duplicate_full_question_ids"]),
        checksum_conflicts=tuple(index["checksum_conflicts"]),
        stale_indexed_papers=tuple(stale_papers),
        orphan_indexed_papers=tuple(sorted(indexed_papers - paired_papers)),
        index_status=str(index["index_status"]),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Print one local audit as JSON; this command has no download path."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus-root",
        type=Path,
        default=DEFAULT_DOWNLOAD_ROOT,
        help="Existing local Economics paper directory.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=_DEFAULT_DB_PATH,
        help="Existing local Economics source-index database.",
    )
    arguments = parser.parse_args(argv)
    report = audit_corpus(
        corpus_root=arguments.corpus_root,
        db_path=arguments.db_path,
    )
    print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
