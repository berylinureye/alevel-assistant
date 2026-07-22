from __future__ import annotations

from dataclasses import dataclass

import pytest

from economics.grading.models import EvidenceOutput
from economics.grading.openai_client import (
    OpenAIStructuredModelClient,
    openai_client_from_environment,
)
from economics.grading.service import GradingModelOutputError


@dataclass
class FakeResponse:
    output_parsed: object


class FakeResponses:
    def __init__(self, parsed: object) -> None:
        self.parsed = parsed
        self.calls: list[dict[str, object]] = []

    def parse(self, **kwargs: object) -> FakeResponse:
        self.calls.append(kwargs)
        return FakeResponse(self.parsed)


class FakeOpenAI:
    def __init__(self, parsed: object) -> None:
        self.responses = FakeResponses(parsed)


def _evidence() -> EvidenceOutput:
    return EvidenceOutput(
        claims=("Claim",),
        analysis_chains=("Claim -> mechanism -> outcome",),
        contextual_application=("Application",),
        evaluation=("Evaluation",),
        judgement=("Judgement",),
        diagram_references=(),
        student_quotes=("Student quote",),
    )


def test_openai_client_uses_responses_parse_with_strict_schema_and_no_storage():
    sdk = FakeOpenAI(_evidence())
    client = OpenAIStructuredModelClient(
        sdk,
        model="gpt-5.6-luna",
        timeout_seconds=45.0,
    )

    returned = client.generate("evidence", "grounded prompt", EvidenceOutput)

    assert returned == _evidence()
    assert client.model_version == "gpt-5.6-luna"
    assert sdk.responses.calls == [
        {
            "model": "gpt-5.6-luna",
            "input": "grounded prompt",
            "text_format": EvidenceOutput,
            "store": False,
            "timeout": 45.0,
        }
    ]


@pytest.mark.parametrize("model", ("", "   ", "bad model/name"))
def test_openai_client_rejects_unsafe_model_identifier(model: str):
    with pytest.raises(ValueError, match="model"):
        OpenAIStructuredModelClient(FakeOpenAI(_evidence()), model=model)


def test_openai_client_rejects_missing_structured_output():
    client = OpenAIStructuredModelClient(FakeOpenAI(None), model="gpt-5.6-luna")

    with pytest.raises(GradingModelOutputError, match="evidence"):
        client.generate("evidence", "prompt", EvidenceOutput)


def test_openai_client_does_not_swallow_provider_exception():
    class FailingResponses:
        def parse(self, **kwargs: object) -> FakeResponse:
            raise RuntimeError("provider secret detail")

    class FailingOpenAI:
        responses = FailingResponses()

    client = OpenAIStructuredModelClient(FailingOpenAI(), model="gpt-5.6-luna")

    with pytest.raises(RuntimeError, match="provider secret detail"):
        client.generate("evidence", "private essay", EvidenceOutput)


def test_environment_factory_returns_none_without_key(monkeypatch):
    monkeypatch.setattr(
        "economics.grading.openai_client.OpenAI", lambda **kwargs: None
    )

    assert openai_client_from_environment({}) is None
    assert openai_client_from_environment({"OPENAI_API_KEY": "   "}) is None


def test_environment_factory_uses_key_and_configured_model(monkeypatch):
    constructed: list[dict[str, object]] = []

    def fake_openai(**kwargs: object) -> FakeOpenAI:
        constructed.append(kwargs)
        return FakeOpenAI(_evidence())

    monkeypatch.setattr("economics.grading.openai_client.OpenAI", fake_openai)
    client = openai_client_from_environment(
        {
            "OPENAI_API_KEY": "local-test-key",
            "ECONOMICS_OPENAI_MODEL": "gpt-5.6-luna",
        }
    )

    assert client is not None
    assert client.model_version == "gpt-5.6-luna"
    assert constructed == [{"api_key": "local-test-key", "max_retries": 0}]


def test_environment_factory_forwards_https_relay_base_url(monkeypatch):
    constructed: list[dict[str, object]] = []

    def fake_openai(**kwargs: object) -> FakeOpenAI:
        constructed.append(kwargs)
        return FakeOpenAI(_evidence())

    monkeypatch.setattr("economics.grading.openai_client.OpenAI", fake_openai)
    client = openai_client_from_environment(
        {
            "OPENAI_API_KEY": "relay-test-key",
            "ECONOMICS_OPENAI_BASE_URL": "  https://api.viviai.cc/v1  ",
            "ECONOMICS_OPENAI_MODEL": "gpt-5.6-luna",
        }
    )

    assert client is not None
    assert constructed == [
        {
            "api_key": "relay-test-key",
            "max_retries": 0,
            "base_url": "https://api.viviai.cc/v1",
        }
    ]


@pytest.mark.parametrize(
    "base_url",
    (
        "http://api.viviai.cc/v1",
        "api.viviai.cc/v1",
        "https://user:pass@api.viviai.cc/v1",
        "https://api.viviai.cc/v1?token=secret",
        "https://api.viviai.cc/v1#fragment",
    ),
)
def test_environment_factory_rejects_unsafe_relay_base_url(
    monkeypatch, base_url: str
):
    monkeypatch.setattr(
        "economics.grading.openai_client.OpenAI",
        lambda **kwargs: FakeOpenAI(_evidence()),
    )

    with pytest.raises(ValueError, match="base URL"):
        openai_client_from_environment(
            {
                "OPENAI_API_KEY": "relay-test-key",
                "ECONOMICS_OPENAI_BASE_URL": base_url,
            }
        )
