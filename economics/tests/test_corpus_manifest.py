import hashlib
from io import BytesIO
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
