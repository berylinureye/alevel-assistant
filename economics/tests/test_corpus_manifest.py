import hashlib
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

from economics.corpus import crawler
from economics.corpus.config import PaperCandidate
from economics.corpus.crawler import download_corpus, generate_candidates
from economics.corpus.manifest import build_manifest


PDF_BYTES = b"%PDF-1.7\nfixture\n%%EOF\n"


class FakeResponse:
    def __init__(self, body=PDF_BYTES, *, status=200, content_type="application/pdf"):
        self._stream = BytesIO(body)
        self.status = status
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
        }

    def read(self, size=-1):
        return self._stream.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_manifest_pairs_question_paper_and_mark_scheme(tmp_path):
    paper_dir = tmp_path / "9708" / "2024"
    paper_dir.mkdir(parents=True)
    qp = paper_dir / "9708_s24_qp_22.pdf"
    ms = paper_dir / "9708_s24_ms_22.pdf"
    qp.write_bytes(PDF_BYTES)
    ms.write_bytes(PDF_BYTES)

    rows = build_manifest(tmp_path)

    assert len(rows) == 1
    assert rows[0].paper_code.canonical == "9708_s24_22"
    assert rows[0].qp_path == qp
    assert rows[0].ms_path == ms
    assert rows[0].qp_sha256 == hashlib.sha256(PDF_BYTES).hexdigest()
    assert rows[0].ms_sha256 == hashlib.sha256(PDF_BYTES).hexdigest()


def test_manifest_excludes_incomplete_pairs_and_reports_missing_asset(tmp_path, caplog):
    paper_dir = tmp_path / "9708" / "2024"
    paper_dir.mkdir(parents=True)
    (paper_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)

    assert build_manifest(tmp_path) == []
    assert "missing ms" in caplog.text.lower()


@pytest.mark.parametrize(
    "relative_directory",
    (Path("9708/2023"), Path("archive/2024")),
)
def test_manifest_rejects_assets_outside_the_exact_subject_year_directory(
    tmp_path, relative_directory
):
    paper_dir = tmp_path / relative_directory
    paper_dir.mkdir(parents=True)
    (paper_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)
    (paper_dir / "9708_s24_ms_22.pdf").write_bytes(PDF_BYTES)

    assert build_manifest(tmp_path) == []


def test_manifest_does_not_pair_assets_across_directories(tmp_path):
    qp_dir = tmp_path / "9708" / "2024"
    ms_dir = tmp_path / "9708" / "2025"
    qp_dir.mkdir(parents=True)
    ms_dir.mkdir(parents=True)
    (qp_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)
    (ms_dir / "9708_s24_ms_22.pdf").write_bytes(PDF_BYTES)

    assert build_manifest(tmp_path) == []


def test_manifest_excludes_an_entire_ambiguous_duplicate_group(tmp_path, caplog):
    paper_dir = tmp_path / "9708" / "2024"
    duplicate_dir = tmp_path / "staging"
    paper_dir.mkdir(parents=True)
    duplicate_dir.mkdir()
    (paper_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)
    (paper_dir / "9708_s24_ms_22.pdf").write_bytes(PDF_BYTES)
    (duplicate_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)

    assert build_manifest(tmp_path) == []
    assert "ambiguous" in caplog.text.lower()


def _symlink_or_skip(link, target, *, target_is_directory=False):
    try:
        link.symlink_to(target, target_is_directory=target_is_directory)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks are unavailable: {exc}")


def test_manifest_rejects_canonical_pdf_symlinks_before_opening_them(tmp_path):
    corpus_root = tmp_path / "corpus"
    paper_dir = corpus_root / "9708" / "2024"
    outside_dir = tmp_path / "outside"
    paper_dir.mkdir(parents=True)
    outside_dir.mkdir()

    outside_qp = outside_dir / "qp.pdf"
    outside_ms = outside_dir / "ms.pdf"
    outside_qp.write_bytes(PDF_BYTES)
    outside_ms.write_bytes(PDF_BYTES)
    _symlink_or_skip(paper_dir / "9708_s24_qp_22.pdf", outside_qp)
    _symlink_or_skip(paper_dir / "9708_s24_ms_22.pdf", outside_ms)

    assert build_manifest(corpus_root) == []


@pytest.mark.parametrize("link_level", ("root", "subject", "year"))
def test_manifest_rejects_symlinks_in_the_canonical_directory_chain(
    tmp_path, link_level
):
    corpus_root = tmp_path / "corpus"
    outside_dir = tmp_path / "outside"

    if link_level == "root":
        real_root = outside_dir / "real-root"
        paper_dir = real_root / "9708" / "2024"
        paper_dir.mkdir(parents=True)
        _symlink_or_skip(corpus_root, real_root, target_is_directory=True)
    elif link_level == "subject":
        real_subject = outside_dir / "9708"
        paper_dir = real_subject / "2024"
        paper_dir.mkdir(parents=True)
        corpus_root.mkdir()
        _symlink_or_skip(
            corpus_root / "9708", real_subject, target_is_directory=True
        )
    else:
        real_year = outside_dir / "2024"
        paper_dir = real_year
        paper_dir.mkdir(parents=True)
        (corpus_root / "9708").mkdir(parents=True)
        _symlink_or_skip(
            corpus_root / "9708" / "2024",
            real_year,
            target_is_directory=True,
        )

    (paper_dir / "9708_s24_qp_22.pdf").write_bytes(PDF_BYTES)
    (paper_dir / "9708_s24_ms_22.pdf").write_bytes(PDF_BYTES)

    assert build_manifest(corpus_root) == []


def test_generate_candidates_uses_strict_deterministic_source_defaults():
    candidates = generate_candidates(year_start=24, year_end=24, sessions=("s",))

    assert len(candidates) == 4 * 3 * 2
    assert candidates[0].filename == "9708_s24_qp_11.pdf"
    assert candidates[0].url == (
        "https://cie.fraft.cn/obj/Common/Fetch/redir/9708_s24_qp_11.pdf"
    )
    assert candidates[-1].filename == "9708_s24_ms_43.pdf"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"sessions": ("../s",)}, "session"),
        ({"types": ("https://evil.test/file",)}, "type"),
        ({"papers": (0,)}, "paper"),
        ({"variants": (4,)}, "variant"),
        ({"year_start": -1}, "year"),
    ],
)
def test_generate_candidates_rejects_unsafe_components(overrides, message):
    kwargs = {"year_start": 24, "year_end": 24, "sessions": ("s",)}
    kwargs.update(overrides)

    with pytest.raises(ValueError, match=message):
        generate_candidates(**kwargs)


def test_direct_candidate_construction_cannot_escape_9708_namespace():
    with pytest.raises(ValueError, match="session"):
        PaperCandidate(
            year=2024,
            session="../s",
            paper=2,
            variant=2,
            file_type="qp",
        )

    with pytest.raises(TypeError):
        PaperCandidate(
            year=2024,
            session="s",
            paper=2,
            variant=2,
            file_type="qp",
            subject="../outside",
        )


def test_download_validates_and_atomically_saves_pdf(tmp_path, monkeypatch):
    requested = []

    def fake_urlopen(request, *, timeout):
        requested.append((request.full_url, timeout))
        return FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    summary = download_corpus(
        (candidate,),
        root=tmp_path,
        request_delay=0,
        retries=0,
        timeout=3,
        max_workers=1,
    )

    destination = tmp_path / "9708" / "2024" / candidate.filename
    assert destination.read_bytes() == PDF_BYTES
    assert requested == [(candidate.url, 3)]
    assert summary.downloaded == 1
    assert summary.results[0].sha256 == hashlib.sha256(PDF_BYTES).hexdigest()
    assert not list(destination.parent.glob("*.part"))


def test_download_skips_an_existing_valid_pdf_without_network(tmp_path, monkeypatch):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]
    destination = tmp_path / "9708" / "2024" / candidate.filename
    destination.parent.mkdir(parents=True)
    destination.write_bytes(PDF_BYTES)

    def fail_urlopen(*_args, **_kwargs):
        raise AssertionError("network must not be used")

    monkeypatch.setattr(crawler, "urlopen", fail_urlopen)
    summary = download_corpus((candidate,), root=tmp_path, request_delay=0)

    assert summary.skipped == 1
    assert summary.results[0].sha256 == hashlib.sha256(PDF_BYTES).hexdigest()


@pytest.mark.parametrize(
    ("body", "content_type", "max_response_bytes"),
    [
        (b"not a pdf", "text/html", 1024),
        (PDF_BYTES * 8, "application/pdf", len(PDF_BYTES)),
    ],
)
def test_download_rejects_invalid_responses_without_leaving_false_pdfs(
    tmp_path, monkeypatch, body, content_type, max_response_bytes
):
    monkeypatch.setattr(
        crawler,
        "urlopen",
        lambda *_args, **_kwargs: FakeResponse(body, content_type=content_type),
    )
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    summary = download_corpus(
        (candidate,),
        root=tmp_path,
        request_delay=0,
        retries=0,
        max_response_bytes=max_response_bytes,
    )

    destination = tmp_path / "9708" / "2024" / candidate.filename
    assert summary.failed == 1
    assert not destination.exists()
    assert not list(destination.parent.glob("*.part"))


def test_download_records_404_and_continues_with_other_candidates(tmp_path, monkeypatch):
    candidates = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp", "ms"),
    )

    def fake_urlopen(request, *, timeout):
        if "_qp_" in request.full_url:
            raise HTTPError(request.full_url, 404, "missing", {}, None)
        return FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    summary = download_corpus(
        candidates,
        root=tmp_path,
        request_delay=0,
        retries=0,
        max_workers=2,
    )

    assert summary.not_found == 1
    assert summary.downloaded == 1
    assert {result.status for result in summary.results} == {"not_found", "downloaded"}


def test_download_retries_only_a_finite_number_of_transient_failures(
    tmp_path, monkeypatch
):
    attempts = 0

    def fake_urlopen(request, *, timeout):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise HTTPError(request.full_url, 503, "busy", {}, None)
        return FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    summary = download_corpus(
        (candidate,),
        root=tmp_path,
        request_delay=0,
        retries=2,
        retry_backoff=0,
        max_workers=1,
    )

    assert attempts == 3
    assert summary.downloaded == 1


def test_download_retries_an_incomplete_protocol_read(tmp_path, monkeypatch):
    attempts = 0

    class TruncatedResponse(FakeResponse):
        def read(self, size=-1):
            raise IncompleteRead(b"%PDF-1.7\n", 100)

    def fake_urlopen(_request, *, timeout):
        nonlocal attempts
        attempts += 1
        return TruncatedResponse() if attempts == 1 else FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    summary = download_corpus(
        (candidate,),
        root=tmp_path,
        request_delay=0,
        retry_backoff=0,
        retries=1,
    )

    assert attempts == 2
    assert summary.downloaded == 1


def test_download_retries_a_silently_truncated_content_length(tmp_path, monkeypatch):
    attempts = 0

    class TruncatedLengthResponse(FakeResponse):
        def __init__(self):
            super().__init__()
            self.headers["Content-Length"] = str(len(PDF_BYTES) + 100)

    def fake_urlopen(_request, *, timeout):
        nonlocal attempts
        attempts += 1
        return TruncatedLengthResponse() if attempts == 1 else FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    summary = download_corpus(
        (candidate,),
        root=tmp_path,
        request_delay=0,
        retry_backoff=0,
        retries=1,
    )

    assert attempts == 2
    assert summary.downloaded == 1


def test_one_unexpected_worker_error_does_not_abort_the_batch(tmp_path, monkeypatch):
    candidates = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp", "ms"),
    )

    def fake_urlopen(request, *, timeout):
        if "_qp_" in request.full_url:
            raise RuntimeError("single-candidate failure")
        return FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)

    summary = download_corpus(
        candidates,
        root=tmp_path,
        request_delay=0,
        retries=0,
        max_workers=2,
    )

    assert summary.failed == 1
    assert summary.downloaded == 1


@pytest.mark.parametrize(
    ("argument", "value"),
    [
        ("request_delay", True),
        ("request_delay", float("nan")),
        ("request_delay", float("inf")),
        ("request_delay", 10**1000),
        ("request_delay", 60.01),
        ("retry_backoff", True),
        ("retry_backoff", float("nan")),
        ("retry_backoff", float("inf")),
        ("retry_backoff", 10**1000),
        ("retry_backoff", 60.01),
        ("timeout", True),
        ("timeout", float("nan")),
        ("timeout", float("inf")),
        ("timeout", 10**1000),
        ("timeout", 120.01),
    ],
)
def test_download_rejects_non_finite_or_unbounded_timing_values(
    tmp_path, argument, value
):
    kwargs = {"request_delay": 0, "retry_backoff": 0, "timeout": 1}
    kwargs[argument] = value

    with pytest.raises(ValueError, match=argument):
        download_corpus((), root=tmp_path, **kwargs)


def test_cli_does_not_allow_an_arbitrary_download_root():
    assert "--root" not in crawler._parser()._option_string_actions


def test_download_rejects_duplicate_candidates_before_network(tmp_path, monkeypatch):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]

    monkeypatch.setattr(
        crawler,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("network must not be used"),
    )

    with pytest.raises(ValueError, match="Duplicate candidate"):
        download_corpus(
            (candidate, candidate), root=tmp_path, request_delay=0, retries=0
        )


def test_download_rejects_candidate_subclasses_before_network(tmp_path, monkeypatch):
    class RedirectedCandidate(PaperCandidate):
        @property
        def url(self):
            return "https://evil.test/override.pdf"

        def local_path(self, root):
            return Path(root).parent / "escaped.pdf"

    candidate = RedirectedCandidate(
        year=2024,
        session="s",
        paper=2,
        variant=2,
        file_type="qp",
    )
    monkeypatch.setattr(
        crawler,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("network must not be used"),
    )

    with pytest.raises(ValueError, match="exact PaperCandidate"):
        download_corpus((candidate,), root=tmp_path, request_delay=0, retries=0)


def test_download_revalidates_candidate_fields_before_network(tmp_path, monkeypatch):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]
    object.__setattr__(candidate, "session", "../s")
    monkeypatch.setattr(
        crawler,
        "urlopen",
        lambda *_args, **_kwargs: pytest.fail("network must not be used"),
    )

    with pytest.raises(ValueError, match="candidate"):
        download_corpus((candidate,), root=tmp_path, request_delay=0, retries=0)


@pytest.mark.parametrize(
    ("status_code", "expected_status"), [(404, "not_found"), (403, "failed")]
)
def test_download_removes_an_invalid_existing_pdf_before_a_network_failure(
    tmp_path, monkeypatch, status_code, expected_status
):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]
    destination = candidate.local_path(tmp_path)
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"not really a PDF")

    def fail_urlopen(request, *, timeout):
        raise HTTPError(request.full_url, status_code, "failure", {}, None)

    monkeypatch.setattr(crawler, "urlopen", fail_urlopen)
    summary = download_corpus(
        (candidate,), root=tmp_path, request_delay=0, retries=0
    )

    assert summary.results[0].status == expected_status
    assert not destination.exists()


def test_download_never_accepts_a_symlink_as_an_existing_pdf(tmp_path, monkeypatch):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]
    outside_pdf = tmp_path / "outside.pdf"
    outside_pdf.write_bytes(PDF_BYTES)
    destination = candidate.local_path(tmp_path)
    destination.parent.mkdir(parents=True)
    _symlink_or_skip(destination, outside_pdf)

    def fail_urlopen(request, *, timeout):
        raise HTTPError(request.full_url, 404, "missing", {}, None)

    monkeypatch.setattr(crawler, "urlopen", fail_urlopen)
    summary = download_corpus(
        (candidate,), root=tmp_path, request_delay=0, retries=0
    )

    assert summary.not_found == 1
    assert not destination.exists()
    assert outside_pdf.read_bytes() == PDF_BYTES


@pytest.mark.parametrize("link_level", ("root", "subject", "year"))
def test_download_rejects_symlinked_destination_directories_before_network(
    tmp_path, monkeypatch, link_level
):
    candidate = generate_candidates(
        year_start=24,
        year_end=24,
        sessions=("s",),
        papers=(2,),
        variants=(2,),
        types=("qp",),
    )[0]
    corpus_root = tmp_path / "corpus"
    outside_dir = tmp_path / "outside"

    if link_level == "root":
        real_root = outside_dir / "real-root"
        real_root.mkdir(parents=True)
        _symlink_or_skip(corpus_root, real_root, target_is_directory=True)
        escaped_destination = real_root / "9708" / "2024" / candidate.filename
    elif link_level == "subject":
        real_subject = outside_dir / "9708"
        real_subject.mkdir(parents=True)
        corpus_root.mkdir()
        _symlink_or_skip(
            corpus_root / "9708", real_subject, target_is_directory=True
        )
        escaped_destination = real_subject / "2024" / candidate.filename
    else:
        real_year = outside_dir / "2024"
        real_year.mkdir(parents=True)
        (corpus_root / "9708").mkdir(parents=True)
        _symlink_or_skip(
            corpus_root / "9708" / "2024",
            real_year,
            target_is_directory=True,
        )
        escaped_destination = real_year / candidate.filename

    requested = []

    def fake_urlopen(request, *, timeout):
        requested.append(request.full_url)
        return FakeResponse()

    monkeypatch.setattr(crawler, "urlopen", fake_urlopen)
    summary = download_corpus(
        (candidate,), root=corpus_root, request_delay=0, retries=0
    )

    assert summary.failed == 1
    assert requested == []
    assert not escaped_destination.exists()
