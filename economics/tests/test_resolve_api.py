from __future__ import annotations

from dataclasses import replace
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from economics.api.app import app as standalone_app
from economics.api.app import create_app
from economics.api.routes import _source_fingerprint
from economics.corpus.repository import CorpusRepository
from economics.domain.papers import PaperCode, QuestionNumber
from economics.domain.sources import QuestionSourcePack


PAPER_INPUT = "9708/22/M/J/24"
PAPER_CODE = PaperCode.parse(PAPER_INPUT)
QP_BYTES = b"%PDF-QP fixture"
MS_BYTES = b"%PDF-MS fixture"
QP_HASH = hashlib.sha256(QP_BYTES).hexdigest()
MS_HASH = hashlib.sha256(MS_BYTES).hexdigest()


def _repository(tmp_path: Path) -> CorpusRepository:
    return CorpusRepository(
        tmp_path / "economics.sqlite3",
        corpus_root=tmp_path / "papers",
    )


def _source_pack(
    question_number: str = "2(b)",
    *,
    confidence: float = 0.95,
    verification_status: str = "verified",
) -> QuestionSourcePack:
    return QuestionSourcePack(
        paper_code=PAPER_CODE,
        question_number=QuestionNumber.parse(question_number),
        question_text="Assess whether the fictional policy improves welfare. [12]",
        max_mark=12,
        qp_pages=(2, 3),
        ms_pages=(5,),
        generic_mark_scheme_text="AO1 Knowledge\nAO2 Analysis\nLevel 3",
        mark_scheme_text="Indicative content\nAnalyse both effects.\nGuidance",
        indicative_content="Analyse both effects.",
        guidance="Accept all valid responses.",
        qp_sha256=QP_HASH,
        ms_sha256=MS_HASH,
        parser_version="economics-source-v1",
        confidence=confidence,
        verification_status=verification_status,
    )


def _write_assets(
    repository: CorpusRepository,
    *,
    qp: bool = True,
    ms: bool = True,
) -> None:
    _write_canonical_assets(repository.corpus_root, qp=qp, ms=ms)


def _write_canonical_assets(
    corpus_root: Path,
    *,
    qp: bool = True,
    ms: bool = True,
) -> None:
    paper_dir = corpus_root / "9708" / "2024"
    paper_dir.mkdir(parents=True, exist_ok=True)
    if qp:
        (paper_dir / "9708_s24_qp_22.pdf").write_bytes(QP_BYTES)
    if ms:
        (paper_dir / "9708_s24_ms_22.pdf").write_bytes(MS_BYTES)


def _client(repository: CorpusRepository) -> TestClient:
    return TestClient(create_app(repository))


def _resolve(
    client: TestClient,
    *,
    paper_code: str = PAPER_INPUT,
    question_number: str = "2(b)",
):
    return client.get(
        "/api/v1/economics/papers/resolve",
        params={
            "paper_code": paper_code,
            "question_number": question_number,
        },
    )


def test_resolve_returns_exact_verified_source_pack_with_complete_provenance(
    tmp_path,
):
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)

    response = _resolve(_client(repository))

    assert response.status_code == 200
    assert response.json() == {
        "status": "resolved",
        "requiresConfirmation": False,
        "questionText": "Assess whether the fictional policy improves welfare. [12]",
        "maxMark": 12,
        "genericMarkSchemeText": "AO1 Knowledge\nAO2 Analysis\nLevel 3",
        "markSchemeText": "Indicative content\nAnalyse both effects.\nGuidance",
        "indicativeContent": "Analyse both effects.",
        "guidance": "Accept all valid responses.",
        "provenance": {
            "paperCanonical": "9708_s24_22",
            "questionNumber": "2(b)",
            "qpSha256": QP_HASH,
            "msSha256": MS_HASH,
            "questionPaperPages": [2, 3],
            "markSchemePages": [5],
            "parserVersion": "economics-source-v1",
            "confidence": 0.95,
            "verificationStatus": "verified",
            "sourceFingerprint": _source_fingerprint(_source_pack()),
        },
    }


def test_resolve_normalises_compact_full_question_number(tmp_path):
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)

    response = _resolve(_client(repository), question_number="2b")

    assert response.status_code == 200
    assert response.json()["provenance"]["questionNumber"] == "2(b)"


@pytest.mark.parametrize(
    ("confidence", "verification_status"),
    ((0.95, "unverified"), (0.79, "verified")),
)
def test_resolve_allows_preview_but_requires_confirmation_for_uncertain_sources(
    tmp_path,
    confidence,
    verification_status,
):
    repository = _repository(tmp_path)
    repository.save(
        _source_pack(
            confidence=confidence,
            verification_status=verification_status,
        )
    )
    _write_assets(repository)

    response = _resolve(_client(repository))

    assert response.status_code == 200
    assert response.json()["status"] == "requires_confirmation"
    assert response.json()["requiresConfirmation"] is True
    assert response.json()["provenance"]["verificationStatus"] == verification_status
    assert response.json()["provenance"]["confidence"] == confidence


def test_resolve_returns_paper_not_found_for_an_unknown_valid_paper(tmp_path):
    response = _resolve(
        _client(_repository(tmp_path)),
        paper_code="9708/31/O/N/23",
        question_number="1",
    )

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "paper_not_found",
            "message": "No Economics paper was found for the supplied paper code.",
            "details": {"paperCanonical": "9708_w23_31"},
        }
    }


@pytest.mark.parametrize(
    ("assets", "missing_assets"),
    (("qp", ["ms"]), ("none", ["qp", "ms"])),
)
def test_resolve_reports_single_or_double_missing_assets_for_a_known_paper(
    tmp_path,
    assets,
    missing_assets,
):
    repository = _repository(tmp_path)
    if assets == "qp":
        _write_assets(repository, ms=False)
    else:
        repository.save(_source_pack())

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "source_incomplete",
            "message": "The exact question paper and mark scheme pair is incomplete.",
            "details": {
                "paperCanonical": "9708_s24_22",
                "missingAssets": missing_assets,
            },
        }
    }


def test_resolve_reports_complete_assets_that_have_not_been_indexed(tmp_path):
    repository = _repository(tmp_path)
    _write_assets(repository)

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "source_not_indexed",
            "message": "The exact source pair is present but has not been indexed.",
            "details": {"paperCanonical": "9708_s24_22"},
        }
    }


def test_resolve_reports_unknown_question_with_available_full_numbers(tmp_path):
    repository = _repository(tmp_path)
    repository.save(
        replace(
            _source_pack("2(a)"),
            question_text="Explain the fictional change. [8]",
            max_mark=8,
        )
    )
    repository.save(_source_pack("2(b)"))
    _write_assets(repository)

    response = _resolve(_client(repository), question_number="3")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "question_not_found",
            "message": "The full question number was not found for this paper.",
            "details": {
                "paperCanonical": "9708_s24_22",
                "questionNumber": "3",
                "availableQuestionNumbers": ["2(a)", "2(b)"],
            },
        }
    }


def test_resolve_refuses_a_rejected_source_pack(tmp_path):
    repository = _repository(tmp_path)
    repository.save(_source_pack(verification_status="rejected"))
    _write_assets(repository)

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "source_rejected",
            "message": "The exact source pack was rejected during review.",
            "details": {
                "paperCanonical": "9708_s24_22",
                "questionNumber": "2(b)",
                "verificationStatus": "rejected",
            },
        }
    }


@pytest.mark.parametrize("symlink_level", ("root", "subject", "year"))
def test_resolve_never_trusts_assets_through_a_symlinked_directory(
    tmp_path,
    symlink_level,
):
    external_root = tmp_path / "external-papers"
    _write_canonical_assets(external_root)
    corpus_root = tmp_path / "configured-papers"
    try:
        if symlink_level == "root":
            corpus_root.symlink_to(external_root, target_is_directory=True)
        elif symlink_level == "subject":
            corpus_root.mkdir()
            (corpus_root / "9708").symlink_to(
                external_root / "9708",
                target_is_directory=True,
            )
        else:
            (corpus_root / "9708").mkdir(parents=True)
            (corpus_root / "9708" / "2024").symlink_to(
                external_root / "9708" / "2024",
                target_is_directory=True,
            )
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    repository = CorpusRepository(
        tmp_path / f"{symlink_level}.sqlite3",
        corpus_root=corpus_root,
    )
    repository.save(_source_pack())

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "source_incomplete",
        "message": "The exact question paper and mark scheme pair is incomplete.",
        "details": {
            "paperCanonical": "9708_s24_22",
            "missingAssets": ["qp", "ms"],
        },
    }


def test_resolve_rejects_valid_pdf_hash_drift_without_leaking_actual_hashes(
    tmp_path,
):
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)
    replacement = b"%PDF-replaced question paper"
    qp_path = (
        repository.corpus_root / "9708" / "2024" / "9708_s24_qp_22.pdf"
    )
    qp_path.write_bytes(replacement)

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "source_stale",
            "message": "The indexed source pack no longer matches the canonical assets.",
            "details": {
                "paperCanonical": "9708_s24_22",
                "questionNumber": "2(b)",
                "reason": "hash_mismatch",
            },
        }
    }
    assert hashlib.sha256(replacement).hexdigest() not in response.text
    assert str(qp_path) not in response.text


def test_resolve_rejects_non_pdf_drift_without_leaking_asset_content(tmp_path):
    repository = _repository(tmp_path)
    repository.save(_source_pack())
    _write_assets(repository)
    invalid_content = b"secret-like non-PDF content"
    ms_path = (
        repository.corpus_root / "9708" / "2024" / "9708_s24_ms_22.pdf"
    )
    ms_path.write_bytes(invalid_content)

    response = _resolve(_client(repository))

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "source_stale",
            "message": "The indexed source pack no longer matches the canonical assets.",
            "details": {
                "paperCanonical": "9708_s24_22",
                "questionNumber": "2(b)",
                "reason": "invalid_asset",
            },
        }
    }
    assert invalid_content.decode() not in response.text
    assert str(ms_path) not in response.text


@pytest.mark.parametrize(
    ("paper_code", "question_number", "field"),
    (
        ("9709/22/M/J/24", "2(b)", "paperCode"),
        (PAPER_INPUT, "02b", "questionNumber"),
        (PAPER_INPUT, "2(B)", "questionNumber"),
    ),
)
def test_resolve_rejects_invalid_identifiers_with_a_structured_400(
    tmp_path,
    paper_code,
    question_number,
    field,
):
    response = _resolve(
        _client(_repository(tmp_path)),
        paper_code=paper_code,
        question_number=question_number,
    )

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "invalid_input",
            "message": "The paper code or question number is invalid.",
            "details": {"fields": [field]},
        }
    }


def test_resolve_bounds_query_length_without_echoing_the_input(tmp_path):
    secret_like_value = "x" * 200

    response = _resolve(
        _client(_repository(tmp_path)),
        paper_code=secret_like_value,
    )

    assert response.status_code == 400
    assert response.json() == {
        "error": {
            "code": "invalid_input",
            "message": "Invalid request query parameters.",
            "details": {"fields": ["paperCode"]},
        }
    }
    assert secret_like_value not in response.text


def test_standalone_app_exposes_only_the_economics_product_routes():
    route_paths = {
        route.path
        for route in standalone_app.routes
        if route.path not in {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    }

    assert route_paths == {
        "/api/v1/economics/papers/resolve",
        "/api/v1/economics/marking-runs",
        "/api/v1/economics/marking-runs/{run_id}",
        "/api/v1/economics/marking-runs/{run_id}/teacher-review",
    }
    assert all("math" not in route.path.lower() for route in standalone_app.routes)
