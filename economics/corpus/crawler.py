"""Polite, resumable downloader for Cambridge 9708 QP/MS PDFs."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
from http.client import HTTPException, IncompleteRead
import json
import math
import os
from pathlib import Path
import stat
import tempfile
import threading
import time
from typing import Iterable, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from economics.corpus.config import (
    DEFAULT_DOWNLOAD_ROOT,
    DEFAULT_PAPERS,
    DEFAULT_SESSIONS,
    DEFAULT_TYPES,
    DEFAULT_VARIANTS,
    PDF_URL_TEMPLATE,
    PaperCandidate,
    SUBJECT_CODE,
)
from economics.corpus.manifest import build_manifest


_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
_USER_AGENT = "A-Level-Economics-Corpus/1.0"
_DEFAULT_MAX_RESPONSE_BYTES = 50 * 1024 * 1024
_MAX_REQUEST_DELAY = 60.0
_MAX_RETRY_BACKOFF = 60.0
_MAX_TIMEOUT = 120.0


@dataclass(frozen=True)
class DownloadResult:
    candidate: PaperCandidate
    status: str
    path: Path | None = None
    sha256: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class DownloadSummary:
    results: tuple[DownloadResult, ...]

    @property
    def downloaded(self) -> int:
        return sum(result.status == "downloaded" for result in self.results)

    @property
    def skipped(self) -> int:
        return sum(result.status == "skipped" for result in self.results)

    @property
    def not_found(self) -> int:
        return sum(result.status == "not_found" for result in self.results)

    @property
    def failed(self) -> int:
        return sum(result.status == "failed" for result in self.results)

    def as_dict(self) -> dict[str, int]:
        return {
            "total": len(self.results),
            "downloaded": self.downloaded,
            "skipped": self.skipped,
            "not_found": self.not_found,
            "failed": self.failed,
        }


def _validated_values(
    name: str,
    values: Sequence[object],
    allowed: frozenset[object],
) -> tuple[object, ...]:
    if not values:
        raise ValueError(f"{name} values must not be empty")
    result = tuple(values)
    if any(isinstance(value, bool) or value not in allowed for value in result):
        raise ValueError(f"Invalid {name} value")
    if len(set(result)) != len(result):
        raise ValueError(f"Duplicate {name} value")
    return result


def generate_candidates(
    *,
    year_start: int,
    year_end: int,
    sessions: Sequence[str] = DEFAULT_SESSIONS,
    papers: Sequence[int] = DEFAULT_PAPERS,
    variants: Sequence[int] = DEFAULT_VARIANTS,
    types: Sequence[str] = DEFAULT_TYPES,
) -> tuple[PaperCandidate, ...]:
    """Generate safe candidate names without accepting a caller-supplied URL."""

    if (
        isinstance(year_start, bool)
        or isinstance(year_end, bool)
        or not isinstance(year_start, int)
        or not isinstance(year_end, int)
        or not 0 <= year_start <= 99
        or not 0 <= year_end <= 99
        or year_end < year_start
    ):
        raise ValueError("Invalid year range; expected two-digit years from 00 to 99")

    safe_sessions = _validated_values("session", sessions, frozenset(DEFAULT_SESSIONS))
    safe_papers = _validated_values("paper", papers, frozenset(DEFAULT_PAPERS))
    safe_variants = _validated_values("variant", variants, frozenset(DEFAULT_VARIANTS))
    safe_types = _validated_values("type", types, frozenset(DEFAULT_TYPES))

    return tuple(
        PaperCandidate(
            year=2000 + year,
            session=session,
            paper=paper,
            variant=variant,
            file_type=file_type,
        )
        for year in range(year_start, year_end + 1)
        for session in safe_sessions
        for paper in safe_papers
        for variant in safe_variants
        for file_type in safe_types
    )


def _hash_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _read_valid_pdf(response: object, max_response_bytes: int) -> bytes:
    headers = getattr(response, "headers", {})
    content_length = headers.get("Content-Length") if headers is not None else None
    expected_length: int | None = None
    if content_length is not None:
        try:
            expected_length = int(content_length)
        except (TypeError, ValueError) as exc:
            raise ValueError("response has an invalid Content-Length") from exc
        if expected_length < 0:
            raise ValueError("response has an invalid Content-Length")
        if expected_length > max_response_bytes:
            raise ValueError("response exceeds maximum PDF size")

    chunks: list[bytes] = []
    received = 0
    while True:
        chunk = response.read(min(1024 * 1024, max_response_bytes - received + 1))
        if not chunk:
            break
        chunks.append(chunk)
        received += len(chunk)
        if received > max_response_bytes:
            raise ValueError("response exceeds maximum PDF size")

    body = b"".join(chunks)
    if expected_length is not None and received < expected_length:
        raise IncompleteRead(body, expected_length - received)
    if expected_length is not None and received > expected_length:
        raise ValueError("response exceeds its declared Content-Length")
    if not body.startswith(b"%PDF-"):
        raise ValueError("response is not a PDF")
    return body


def _existing_pdf(path: Path, max_response_bytes: int) -> bytes | None:
    try:
        if path.stat().st_size > max_response_bytes:
            return None
        body = path.read_bytes()
    except OSError:
        return None
    return body if body.startswith(b"%PDF-") else None


def _candidate_filename(candidate: PaperCandidate) -> str:
    return (
        f"{SUBJECT_CODE}_{candidate.session}{candidate.year % 100:02d}_"
        f"{candidate.file_type}_{candidate.paper}{candidate.variant}.pdf"
    )


def _candidate_url(candidate: PaperCandidate) -> str:
    return PDF_URL_TEMPLATE.format(filename=_candidate_filename(candidate))


def _candidate_path(candidate: PaperCandidate, root: Path) -> Path:
    return (
        Path(root)
        / SUBJECT_CODE
        / str(candidate.year)
        / _candidate_filename(candidate)
    )


def _candidate_directories(
    candidate: PaperCandidate,
    root: Path,
) -> tuple[Path, Path, Path]:
    destination_root = Path(root)
    subject_directory = destination_root / SUBJECT_CODE
    year_directory = subject_directory / str(candidate.year)
    return destination_root, subject_directory, year_directory


def _is_real_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except OSError:
        return False


def _ensure_real_directory(path: Path) -> bool:
    """Create a missing directory without ever accepting a symlink as one."""

    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        parent = path.parent
        if parent == path or not _ensure_real_directory(parent):
            return False
        try:
            path.mkdir()
        except FileExistsError:
            pass
        except OSError:
            return False
        return _is_real_directory(path)
    except OSError:
        return False
    return stat.S_ISDIR(mode)


def _prepare_candidate_directory(candidate: PaperCandidate, root: Path) -> bool:
    directories = _candidate_directories(candidate, root)
    return all(_ensure_real_directory(directory) for directory in directories)


def _candidate_directory_is_safe(candidate: PaperCandidate, root: Path) -> bool:
    return all(
        _is_real_directory(directory)
        for directory in _candidate_directories(candidate, root)
    )


def _validated_timing(
    name: str,
    value: float,
    *,
    maximum: float,
    allow_zero: bool,
) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number")
    lower_bound_is_valid = value >= 0 if allow_zero else value > 0
    if (
        not lower_bound_is_valid
        or value > maximum
        or not math.isfinite(value)
    ):
        comparator = ">=" if allow_zero else ">"
        raise ValueError(
            f"{name} must be a finite number {comparator} 0 "
            f"and <= {maximum}"
        )
    return float(value)


def _validated_candidates(
    candidates: Iterable[PaperCandidate],
) -> tuple[PaperCandidate, ...]:
    validated: list[PaperCandidate] = []
    for candidate in candidates:
        if type(candidate) is not PaperCandidate:
            raise ValueError("candidates must be exact PaperCandidate instances")
        try:
            rebuilt = PaperCandidate(
                year=candidate.year,
                session=candidate.session,
                paper=candidate.paper,
                variant=candidate.variant,
                file_type=candidate.file_type,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid candidate fields") from exc
        if candidate != rebuilt:
            raise ValueError("Invalid candidate fields")
        validated.append(rebuilt)

    result = tuple(validated)
    if len(set(result)) != len(result):
        raise ValueError("Duplicate candidate")
    return result


def _atomic_write(path: Path, body: bytes) -> None:
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".part",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


class _RequestGate:
    def __init__(self, delay: float) -> None:
        self._delay = delay
        self._lock = threading.Lock()
        self._last_request = 0.0

    def wait(self) -> None:
        with self._lock:
            remaining = self._delay - (time.monotonic() - self._last_request)
            if remaining > 0:
                time.sleep(remaining)
            self._last_request = time.monotonic()


def download_corpus(
    candidates: Iterable[PaperCandidate],
    *,
    root: Path = DEFAULT_DOWNLOAD_ROOT,
    request_delay: float = 1.0,
    retries: int = 2,
    retry_backoff: float = 1.0,
    timeout: float = 30.0,
    max_workers: int = 1,
    max_response_bytes: int = _DEFAULT_MAX_RESPONSE_BYTES,
) -> DownloadSummary:
    """Download generated candidates and return a result for every candidate."""

    if not isinstance(max_workers, int) or isinstance(max_workers, bool) or not 1 <= max_workers <= 8:
        raise ValueError("max_workers must be between 1 and 8")
    if not isinstance(retries, int) or isinstance(retries, bool) or not 0 <= retries <= 5:
        raise ValueError("retries must be between 0 and 5")
    request_delay = _validated_timing(
        "request_delay", request_delay, maximum=_MAX_REQUEST_DELAY, allow_zero=True
    )
    retry_backoff = _validated_timing(
        "retry_backoff", retry_backoff, maximum=_MAX_RETRY_BACKOFF, allow_zero=True
    )
    timeout = _validated_timing(
        "timeout", timeout, maximum=_MAX_TIMEOUT, allow_zero=False
    )
    if not isinstance(max_response_bytes, int) or isinstance(max_response_bytes, bool) or max_response_bytes < 5:
        raise ValueError("max_response_bytes must be at least 5")

    items = _validated_candidates(candidates)

    destination_root = Path(root)
    gate = _RequestGate(request_delay)
    directory_lock = threading.Lock()

    def _download_one(candidate: PaperCandidate) -> DownloadResult:
        destination = _candidate_path(candidate, destination_root)
        with directory_lock:
            if not _prepare_candidate_directory(candidate, destination_root):
                return DownloadResult(
                    candidate,
                    "failed",
                    error="unsafe destination directory",
                )
            if destination.is_symlink():
                try:
                    destination.unlink()
                except OSError as exc:
                    return DownloadResult(
                        candidate,
                        "failed",
                        error=f"cannot remove invalid destination: {type(exc).__name__}",
                    )
            existing = _existing_pdf(destination, max_response_bytes)
            if existing is not None:
                return DownloadResult(
                    candidate, "skipped", destination, _hash_bytes(existing)
                )
            if destination.is_symlink() or destination.exists():
                try:
                    destination.unlink()
                except OSError as exc:
                    return DownloadResult(
                        candidate,
                        "failed",
                        error=f"cannot remove invalid destination: {type(exc).__name__}",
                    )

        for attempt in range(retries + 1):
            try:
                with directory_lock:
                    if not _candidate_directory_is_safe(
                        candidate, destination_root
                    ):
                        return DownloadResult(
                            candidate,
                            "failed",
                            error="unsafe destination directory",
                        )
                gate.wait()
                candidate_url = _candidate_url(candidate)
                request = Request(candidate_url, headers={"User-Agent": _USER_AGENT})
                with urlopen(request, timeout=timeout) as response:
                    status = getattr(response, "status", 200)
                    if status != 200:
                        raise HTTPError(candidate_url, status, "unexpected status", {}, None)
                    body = _read_valid_pdf(response, max_response_bytes)
                with directory_lock:
                    if not _candidate_directory_is_safe(
                        candidate, destination_root
                    ):
                        return DownloadResult(
                            candidate,
                            "failed",
                            error="unsafe destination directory",
                        )
                    _atomic_write(destination, body)
                return DownloadResult(candidate, "downloaded", destination, _hash_bytes(body))
            except HTTPError as exc:
                if exc.code == 404:
                    return DownloadResult(candidate, "not_found", error="HTTP 404")
                if exc.code not in _TRANSIENT_HTTP_CODES or attempt >= retries:
                    return DownloadResult(candidate, "failed", error=f"HTTP {exc.code}")
            except (URLError, TimeoutError, OSError, HTTPException) as exc:
                if attempt >= retries:
                    return DownloadResult(candidate, "failed", error=type(exc).__name__)
            except ValueError as exc:
                return DownloadResult(candidate, "failed", error=str(exc))

            if retry_backoff:
                time.sleep(retry_backoff * (attempt + 1))

        return DownloadResult(candidate, "failed", error="retry limit reached")

    def download_one(candidate: PaperCandidate) -> DownloadResult:
        try:
            return _download_one(candidate)
        except Exception as exc:
            return DownloadResult(
                candidate,
                "failed",
                error=f"unexpected {type(exc).__name__}: {exc}",
            )

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        results = tuple(executor.map(download_one, items))
    return DownloadSummary(results)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Download Cambridge 9708 Economics QP/MS PDFs")
    parser.add_argument("--year-start", type=int, default=20)
    parser.add_argument("--year-end", type=int, default=26)
    parser.add_argument("--sessions", nargs="+", choices=DEFAULT_SESSIONS, default=DEFAULT_SESSIONS)
    parser.add_argument("--papers", nargs="+", type=int, choices=DEFAULT_PAPERS, default=DEFAULT_PAPERS)
    parser.add_argument("--variants", nargs="+", type=int, choices=DEFAULT_VARIANTS, default=DEFAULT_VARIANTS)
    parser.add_argument("--types", nargs="+", choices=DEFAULT_TYPES, default=DEFAULT_TYPES)
    parser.add_argument("--request-delay", type=float, default=1.0)
    parser.add_argument("--max-workers", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=2)
    return parser


def main() -> None:
    args = _parser().parse_args()
    candidates = generate_candidates(
        year_start=args.year_start,
        year_end=args.year_end,
        sessions=args.sessions,
        papers=args.papers,
        variants=args.variants,
        types=args.types,
    )
    summary = download_corpus(
        candidates,
        root=DEFAULT_DOWNLOAD_ROOT,
        request_delay=args.request_delay,
        retries=args.retries,
        timeout=args.timeout,
        max_workers=args.max_workers,
    )
    payload = summary.as_dict()
    payload["paired_papers"] = len(build_manifest(DEFAULT_DOWNLOAD_ROOT))
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
