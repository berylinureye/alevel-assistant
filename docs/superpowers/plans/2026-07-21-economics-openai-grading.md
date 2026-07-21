# Economics OpenAI Grading Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect the standalone Economics assistant to the official OpenAI Responses API with `gpt-5.6-luna` as the configurable default model.

**Architecture:** Add an Economics-owned adapter implementing the existing `StructuredModelClient` protocol, then construct it only at the API composition boundary when `OPENAI_API_KEY` is present. Preserve explicit test injection, the current three-pass `GradingService`, source confirmation, privacy checks, and sanitized HTTP errors.

**Tech Stack:** Python 3, FastAPI, Pydantic 2, official `openai` Python SDK, `python-dotenv`, pytest.

## Global Constraints

- Use the official OpenAI Responses API.
- Default to `gpt-5.6-luna`; allow a non-empty `ECONOMICS_OPENAI_MODEL` override.
- Read the secret only from `OPENAI_API_KEY`; never commit, return, or log it.
- Set `store=False` for every provider request.
- Do not persist or log Essay/source text in the adapter.
- Do not add automatic retries that could multiply paid requests.
- Missing configuration must retain `503 model_not_configured`.
- Provider failures must remain sanitized as `502 grading_model_failed`; missing or invalid structured output must remain `502 invalid_model_output`.
- Unit and integration tests must use a fake SDK transport and make no paid network requests.
- Explicit `create_app(..., grading_service=...)` injection takes precedence over environment configuration, including explicit `None`.

---

## File Structure

- Create `economics/grading/openai_client.py`: OpenAI Responses API adapter and environment-backed client factory.
- Create `economics/tests/test_openai_grading_client.py`: isolated adapter and configuration tests using fake Responses objects.
- Modify `economics/grading/__init__.py`: export the adapter/factory through the package boundary.
- Modify `economics/api/app.py`: load the repository-root `.env` and construct the default grading service without changing explicit injection behavior.
- Modify `economics/tests/test_marking_api.py`: composition tests for missing key, configured key, and explicit injection precedence.
- Modify `.env.example`: document empty `OPENAI_API_KEY` and the Economics model default.
- Modify `economics/README.md`: document local configuration, restart, and manual acceptance steps.

### Task 1: OpenAI Structured Model Adapter

**Files:**
- Create: `economics/grading/openai_client.py`
- Create: `economics/tests/test_openai_grading_client.py`
- Modify: `economics/grading/__init__.py`

**Interfaces:**
- Consumes: `StructuredModelClient.generate(stage, prompt, response_model)` from `economics.grading.models`.
- Produces: `OpenAIStructuredModelClient(client, model, timeout_seconds=60.0)` and `openai_client_from_environment(environ=None)`.
- `generate(...)` returns an instance of the supplied `StrictStructuredModel` subclass or raises `GradingModelOutputError` for an incomplete/invalid structured response.

- [ ] **Step 1: Write failing constructor and request-shape tests**

Add fake SDK objects and these behaviors to `economics/tests/test_openai_grading_client.py`:

```python
from __future__ import annotations

from dataclasses import dataclass

import pytest

from economics.grading.models import EvidenceOutput
from economics.grading.openai_client import OpenAIStructuredModelClient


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
        claims=["Claim"],
        analysis_chains=["Claim -> mechanism -> outcome"],
        contextual_application=["Application"],
        evaluation=["Evaluation"],
        judgement="Judgement",
        diagram_references=[],
        student_quotes=["Student quote"],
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
    assert sdk.responses.calls == [{
        "model": "gpt-5.6-luna",
        "input": "grounded prompt",
        "text_format": EvidenceOutput,
        "store": False,
        "timeout": 45.0,
    }]


@pytest.mark.parametrize("model", ("", "   ", "bad model/name"))
def test_openai_client_rejects_unsafe_model_identifier(model: str):
    with pytest.raises(ValueError, match="model"):
        OpenAIStructuredModelClient(FakeOpenAI(_evidence()), model=model)
```

- [ ] **Step 2: Run the new tests and verify RED**

Run:

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests\test_openai_grading_client.py -q
```

Expected: collection fails because `economics.grading.openai_client` does not exist.

- [ ] **Step 3: Implement the minimal adapter**

Create `economics/grading/openai_client.py` with:

```python
"""Official OpenAI Responses API adapter for Economics structured grading."""

from __future__ import annotations

import re
from typing import Any

from economics.grading.models import (
    GradingStage,
    ResponseModel,
)
from economics.grading.service import GradingModelOutputError


DEFAULT_ECONOMICS_OPENAI_MODEL = "gpt-5.6-luna"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 60.0
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", re.ASCII)


class OpenAIStructuredModelClient:
    def __init__(
        self,
        client: Any,
        *,
        model: str = DEFAULT_ECONOMICS_OPENAI_MODEL,
        timeout_seconds: float = DEFAULT_OPENAI_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(model, str) or _MODEL_ID.fullmatch(model) is None:
            raise ValueError("OpenAI model must be a safe non-empty identifier")
        if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 300:
            raise ValueError("OpenAI timeout must be between 0 and 300 seconds")
        self._client = client
        self._model = model
        self._timeout_seconds = float(timeout_seconds)

    @property
    def model_version(self) -> str:
        return self._model

    def generate(
        self,
        stage: GradingStage,
        prompt: str,
        response_model: type[ResponseModel],
    ) -> object:
        response = self._client.responses.parse(
            model=self._model,
            input=prompt,
            text_format=response_model,
            store=False,
            timeout=self._timeout_seconds,
        )
        parsed = response.output_parsed
        if not isinstance(parsed, response_model):
            raise GradingModelOutputError(
                f"OpenAI returned no valid structured output for {stage}."
            )
        return parsed
```

Export `OpenAIStructuredModelClient`, `DEFAULT_ECONOMICS_OPENAI_MODEL`, and the later factory from `economics/grading/__init__.py` without changing existing exports.

- [ ] **Step 4: Run the adapter tests and verify GREEN**

Run the Task 1 command. Expected: all Task 1 tests pass.

- [ ] **Step 5: Add failing incomplete-output and provider-propagation tests**

Add:

```python
from economics.grading.service import GradingModelOutputError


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
```

- [ ] **Step 6: Run tests and verify GREEN without changing the route**

Run the Task 1 command. Expected: all adapter tests pass; the route remains responsible for sanitizing propagated provider failures.

- [ ] **Step 7: Commit Task 1**

```powershell
git add economics/grading/openai_client.py economics/grading/__init__.py economics/tests/test_openai_grading_client.py
git commit -m "feat: add Economics OpenAI grading client"
```

### Task 2: Environment-Backed Client Factory

**Files:**
- Modify: `economics/grading/openai_client.py`
- Modify: `economics/tests/test_openai_grading_client.py`

**Interfaces:**
- Consumes: a mapping containing `OPENAI_API_KEY` and optional `ECONOMICS_OPENAI_MODEL`.
- Produces: `openai_client_from_environment(environ: Mapping[str, str] | None = None) -> OpenAIStructuredModelClient | None`.

- [ ] **Step 1: Write failing environment factory tests**

Use `monkeypatch` to replace the module's `OpenAI` symbol so no network client is created:

```python
def test_environment_factory_returns_none_without_key(monkeypatch):
    monkeypatch.setattr("economics.grading.openai_client.OpenAI", lambda **kwargs: None)
    assert openai_client_from_environment({}) is None
    assert openai_client_from_environment({"OPENAI_API_KEY": "   "}) is None


def test_environment_factory_uses_key_and_configured_model(monkeypatch):
    constructed: list[dict[str, object]] = []

    def fake_openai(**kwargs: object) -> FakeOpenAI:
        constructed.append(kwargs)
        return FakeOpenAI(_evidence())

    monkeypatch.setattr("economics.grading.openai_client.OpenAI", fake_openai)
    client = openai_client_from_environment({
        "OPENAI_API_KEY": "local-test-key",
        "ECONOMICS_OPENAI_MODEL": "gpt-5.6-luna",
    })

    assert client is not None
    assert client.model_version == "gpt-5.6-luna"
    assert constructed == [{"api_key": "local-test-key", "max_retries": 0}]
```

- [ ] **Step 2: Run the factory tests and verify RED**

Run the Task 1 test command. Expected: import/name failure for `openai_client_from_environment`.

- [ ] **Step 3: Implement the factory with no retry multiplication**

Add imports and implementation:

```python
import os
from collections.abc import Mapping
from openai import OpenAI


def openai_client_from_environment(
    environ: Mapping[str, str] | None = None,
) -> OpenAIStructuredModelClient | None:
    values = os.environ if environ is None else environ
    api_key = values.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    model = values.get(
        "ECONOMICS_OPENAI_MODEL",
        DEFAULT_ECONOMICS_OPENAI_MODEL,
    ).strip() or DEFAULT_ECONOMICS_OPENAI_MODEL
    sdk = OpenAI(api_key=api_key, max_retries=0)
    return OpenAIStructuredModelClient(sdk, model=model)
```

- [ ] **Step 4: Run all adapter/factory tests and verify GREEN**

Run the Task 1 test command. Expected: all tests pass and no network activity occurs.

- [ ] **Step 5: Commit Task 2**

```powershell
git add economics/grading/openai_client.py economics/tests/test_openai_grading_client.py
git commit -m "feat: configure Economics OpenAI client from environment"
```

### Task 3: Compose the Default Grading Service

**Files:**
- Modify: `economics/api/app.py`
- Modify: `economics/tests/test_marking_api.py`

**Interfaces:**
- Consumes: `openai_client_from_environment()` and repository-root `.env`.
- Produces: `_default_grading_service() -> GradingService | None`; `create_app()` auto-configures only when its grading-service argument is omitted.

- [ ] **Step 1: Write failing composition tests**

Add tests that isolate the real environment:

```python
import economics.api.app as app_module


def test_default_app_has_no_model_when_environment_factory_returns_none(monkeypatch):
    monkeypatch.setattr(app_module, "_default_grading_service", lambda: None)
    application = create_app()
    assert application.state.economics_grading_service is None


def test_default_app_uses_environment_backed_grading_service(monkeypatch):
    service = RecordingGradingService()
    monkeypatch.setattr(app_module, "_default_grading_service", lambda: service)
    application = create_app()
    assert application.state.economics_grading_service is service


def test_explicit_none_does_not_consult_environment_grading_factory(monkeypatch):
    calls: list[bool] = []
    monkeypatch.setattr(
        app_module,
        "_default_grading_service",
        lambda: calls.append(True),
    )
    application = create_app(grading_service=None)
    assert application.state.economics_grading_service is None
    assert calls == []
```

Use the existing `RecordingGradingService` in `test_marking_api.py`.

- [ ] **Step 2: Run the three tests and verify RED**

Run:

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests\test_marking_api.py -k "default_app or explicit_none" -q
```

Expected: failures because `_default_grading_service` and omitted-vs-explicit-None behavior do not exist.

- [ ] **Step 3: Add the composition boundary**

In `economics/api/app.py`, add:

```python
from dotenv import load_dotenv
from economics.grading.openai_client import openai_client_from_environment


_UNSET = object()
_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _default_grading_service() -> GradingService | None:
    load_dotenv(_REPOSITORY_ROOT / ".env", override=False)
    client = openai_client_from_environment()
    return None if client is None else GradingService(client)
```

Change the factory parameter and assignment:

```python
def create_app(
    repository: CorpusRepository | None = None,
    grading_service: GradingService | None | object = _UNSET,
    run_store: MarkingRunStore | None = None,
) -> FastAPI:
    configured_grading_service = (
        _default_grading_service()
        if grading_service is _UNSET
        else grading_service
    )
    # ...
    application.state.economics_grading_service = configured_grading_service
```

Keep the module-level `app = create_app()` unchanged so the normal Uvicorn command uses `.env`. Do not load `.env` in tests that explicitly pass a grading service or `None`.

- [ ] **Step 4: Run composition tests and verify GREEN**

Run the Task 3 command. Expected: all selected tests pass.

- [ ] **Step 5: Verify existing missing-model API behavior**

Run:

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests\test_marking_api.py -k "missing_model" -q
```

Expected: existing test returns `503 model_not_configured` because it explicitly injects `grading_service=None`.

- [ ] **Step 6: Commit Task 3**

```powershell
git add economics/api/app.py economics/tests/test_marking_api.py
git commit -m "feat: enable environment-backed Economics grading"
```

### Task 4: Provider Failure Sanitization at the HTTP Boundary

**Files:**
- Modify: `economics/tests/test_marking_api.py`
- Modify: `economics/api/routes.py` only if the existing behavior fails the regression tests.

**Interfaces:**
- Consumes: provider exceptions propagated by `OpenAIStructuredModelClient`.
- Produces: existing sanitized error envelopes with no provider message, key, prompt, or Essay content.

- [ ] **Step 1: Add a failing-or-confirming provider sanitization regression test**

Add a service/model fake whose grading call raises `RuntimeError("sk-secret private essay")`, submit through the existing `_create_run` helper, and assert:

```python
assert response.status_code == 502
assert response.json() == {
    "error": {
        "code": "grading_model_failed",
        "message": "The Economics grading model failed.",
        "details": {},
    }
}
assert "sk-secret" not in response.text
assert "private essay" not in response.text
```

- [ ] **Step 2: Run the focused test**

Run:

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests\test_marking_api.py -k "provider_failure" -q
```

Expected: PASS under the current generic exception handler. If it fails, proceed to Step 3; if it passes, do not edit production routes.

- [ ] **Step 3: Make the smallest route correction only if RED**

Retain the current generic structure in `create_marking_run`:

```python
except Exception as exc:
    raise ResolveApiError(
        502,
        "grading_model_failed",
        "The Economics grading model failed.",
        {},
    ) from exc
```

Do not log or return `str(exc)`.

- [ ] **Step 4: Run the focused test and verify GREEN**

Run the Task 4 command. Expected: pass with the exact sanitized response.

- [ ] **Step 5: Commit Task 4**

```powershell
git add economics/tests/test_marking_api.py economics/api/routes.py
git commit -m "test: protect Economics provider error details"
```

If `economics/api/routes.py` was unchanged, omit it from `git add`.

### Task 5: Configuration Documentation

**Files:**
- Modify: `.env.example`
- Modify: `economics/README.md`

**Interfaces:**
- Consumes: the final environment variable names and startup behavior.
- Produces: copy-safe local setup and acceptance instructions without any real secret.

- [ ] **Step 1: Update `.env.example` with empty declarations**

Add above unrelated provider variables:

```env
# Official OpenAI API for the standalone Economics grading assistant.
OPENAI_API_KEY=
ECONOMICS_OPENAI_MODEL=gpt-5.6-luna
```

- [ ] **Step 2: Replace the obsolete model hold in `economics/README.md`**

Document:

```markdown
## OpenAI grading configuration

Create a repository-root `.env` file (never commit it):

```env
OPENAI_API_KEY=
ECONOMICS_OPENAI_MODEL=gpt-5.6-luna
```

Paste the local API key after `OPENAI_API_KEY=` and restart the Economics API.
If the key is absent, source resolution remains available but grading returns
`503 model_not_configured`. Automated tests use fake clients and do not make
paid OpenAI requests.
```

Keep the existing local verification commands. Remove only the sentence claiming the standalone API deliberately always returns `model_not_configured`.

- [ ] **Step 3: Verify documentation contains no secret-shaped value**

Run:

```powershell
rg -n "OPENAI_API_KEY=.+|sk-[A-Za-z0-9]" .env.example economics\README.md
```

Expected: no match containing a non-empty key; the model line is allowed.

- [ ] **Step 4: Commit Task 5**

```powershell
git add .env.example economics/README.md
git commit -m "docs: explain Economics OpenAI setup"
```

### Task 6: Full Verification and Local Handoff

**Files:**
- Verify only; do not commit `.env`, PDFs, SQLite databases, or runtime logs.

**Interfaces:**
- Consumes: all preceding tasks and the user's locally configured `.env`.
- Produces: a running local API ready for the user's paid manual grading test.

- [ ] **Step 1: Run the adapter and Economics API suites**

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests\test_openai_grading_client.py economics\tests\test_marking_api.py economics\tests\test_grading_service.py -q
```

Expected: zero failures. Any pre-existing Windows-only skip must be reported by exact count.

- [ ] **Step 2: Run the complete Economics backend suite**

```powershell
$env:PYTHONPATH=(Get-Location).Path
.\.venv\Scripts\python.exe -m pytest economics\tests -q
```

Expected: zero failures. If unrelated baseline failures remain, compare them with the recorded baseline and report them explicitly rather than claiming a clean suite.

- [ ] **Step 3: Run frontend tests and production build**

```powershell
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd' --dir economics/frontend test -- --run
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd' --dir economics/frontend build
```

Expected: all frontend tests pass and Vite exits successfully.

- [ ] **Step 4: Verify the real key is ignored without printing it**

```powershell
$git='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\git\cmd\git.exe'
& $git check-ignore -q -- .env
if ($LASTEXITCODE -ne 0) { throw '.env is not ignored' }
$configured = [bool](Get-Content .env | Where-Object { $_ -match '^OPENAI_API_KEY=.+$' })
if (-not $configured) { throw 'OPENAI_API_KEY is not configured' }
```

Expected: exit code 0 and no secret output.

- [ ] **Step 5: Restart the local Economics API**

Stop only the process listening on `127.0.0.1:8000`, then start:

```powershell
Start-Process -FilePath '.\.venv\Scripts\python.exe' `
  -ArgumentList '-m','uvicorn','economics.api.app:app','--host','127.0.0.1','--port','8000' `
  -WorkingDirectory (Get-Location).Path `
  -WindowStyle Hidden
```

Wait until `http://127.0.0.1:8000/openapi.json` returns HTTP 200. Starting the server must not call OpenAI.

- [ ] **Step 6: Perform free local readiness checks**

Resolve `9708/42/F/M/23`, Question `3` through
`GET /api/v1/economics/papers/resolve` and confirm:

- HTTP 200;
- `maxMark` is `20`;
- parser/source fingerprint is current;
- no OpenAI request has been made.

- [ ] **Step 7: Hand off the paid manual acceptance test to the user**

In the existing frontend at `http://127.0.0.1:3010/`, the user:

1. enters `9708/42/F/M/23` and Question `3`;
2. matches and confirms the QP/MS source;
3. pastes the student's Essay;
4. clicks the grading button once.

This is the first real OpenAI call and may incur API charges. Success means a complete evidence-first result is displayed with AO judgements, final mark out of 20, confidence/review status, and provenance showing `gpt-5.6-luna`.

- [ ] **Step 8: Review final diff and commit any verification-only corrections**

```powershell
git status --short
git diff --check
git diff --stat
```

Expected: `.env`, local PDFs, SQLite databases, and logs are absent from tracked changes. Commit only intentional source/test/documentation corrections with a scoped message.
