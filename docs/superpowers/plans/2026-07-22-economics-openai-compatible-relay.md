# Economics OpenAI-Compatible Relay Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow Economics grading to send its existing structured OpenAI requests through the configured ViVi OpenAI-compatible endpoint.

**Architecture:** Extend the environment factory at the SDK-construction boundary only. Validate an optional HTTPS relay URL, pass it to `OpenAI`, and leave the structured grading client and API sanitization unchanged; then verify compatibility with one redacted live probe.

**Tech Stack:** Python 3.12, OpenAI Python SDK, pytest, python-dotenv, FastAPI

## Global Constraints

- `ECONOMICS_OPENAI_BASE_URL` is optional; absence preserves the official OpenAI endpoint.
- The initial relay URL is exactly `https://api.viviai.cc/v1` and the model is exactly `gpt-5.6-luna`.
- Accept only absolute HTTPS URLs with no username, password, query, or fragment.
- Never log or commit the API key, full student essay, or full provider response.
- Do not add Chat Completions fallback without evidence that ViVi rejects Responses API or Structured Outputs.
- Automated tests must not make network requests.

---

### Task 1: Validate and forward the relay base URL

**Files:**
- Modify: `economics/grading/openai_client.py`
- Test: `economics/tests/test_openai_grading_client.py`
- Modify: `.env.example`

**Interfaces:**
- Consumes: `openai_client_from_environment(environ: Mapping[str, str] | None = None)` and `ECONOMICS_OPENAI_BASE_URL`.
- Produces: an `OpenAIStructuredModelClient | None`; the wrapped SDK is constructed with `base_url: str` only when the environment value is non-empty.

- [ ] **Step 1: Write failing factory and validation tests**

Append these tests to `economics/tests/test_openai_grading_client.py`:

```python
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
```

- [ ] **Step 2: Run the focused tests and confirm the new behavior fails**

Run:

```powershell
$env:PYTHONPATH='.'
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests/test_openai_grading_client.py
```

Expected: the forwarding test fails because `base_url` is absent and the unsafe URL cases fail because no `ValueError` is raised.

- [ ] **Step 3: Implement minimal URL validation and SDK forwarding**

In `economics/grading/openai_client.py`, import `urlsplit`:

```python
from urllib.parse import urlsplit
```

Add this helper above `openai_client_from_environment`:

```python
def _validated_base_url(raw_value: str) -> str | None:
    value = raw_value.strip()
    if not value:
        return None
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("OpenAI base URL must be a safe absolute HTTPS URL")
    return value.rstrip("/")
```

Replace the SDK-construction line in `openai_client_from_environment` with:

```python
    base_url = _validated_base_url(
        values.get("ECONOMICS_OPENAI_BASE_URL", "")
    )
    sdk_options: dict[str, object] = {
        "api_key": api_key,
        "max_retries": 0,
    }
    if base_url is not None:
        sdk_options["base_url"] = base_url
    sdk = OpenAI(**sdk_options)
```

- [ ] **Step 4: Document the optional configuration**

Add this line immediately below `OPENAI_API_KEY=` in `.env.example`:

```env
ECONOMICS_OPENAI_BASE_URL=
```

Keep the example blank so cloning the repository retains official OpenAI behavior.

- [ ] **Step 5: Run focused and complete Economics tests**

Run:

```powershell
$env:PYTHONPATH='.'
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests/test_openai_grading_client.py
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests
```

Expected: all focused tests pass, followed by the complete Economics suite passing with no new failures.

- [ ] **Step 6: Commit the tested configuration support**

```powershell
git add economics/grading/openai_client.py economics/tests/test_openai_grading_client.py .env.example
git commit -m "feat: support economics OpenAI relay endpoint"
```

### Task 2: Verify ViVi compatibility and restart the local application

**Files:**
- Read only: `.env`
- No tracked files change unless the probe proves a separate compatibility defect.

**Interfaces:**
- Consumes: `OPENAI_API_KEY`, `ECONOMICS_OPENAI_BASE_URL`, and `ECONOMICS_OPENAI_MODEL` loaded from `.env`.
- Produces: a redacted compatibility result for authentication, model access, and `responses.parse`; if successful, local API on `127.0.0.1:8000` and frontend on `127.0.0.1:3010`.

- [ ] **Step 1: Validate configuration presence without printing secrets**

Run a read-only check that reports only whether each variable is present and confirms the non-secret base URL and model equal the approved values. Expected: key present, base URL `https://api.viviai.cc/v1`, model `gpt-5.6-luna`.

- [ ] **Step 2: Send one minimal structured-output probe**

Use the project virtual environment and the same `OpenAI(base_url=..., api_key=...)` construction as production. Define a strict Pydantic response containing only `ok: bool`, call `responses.parse` with `input="Return ok=true."`, `store=False`, and a 30-second timeout, and print only:

```text
API_CALL_OK
MODEL gpt-5.6-luna
OUTPUT_VALID True
```

On failure, print only the exception class, HTTP status, provider error code, and a message with the complete key replaced by `[REDACTED]`. Never print the prompt or response body.

- [ ] **Step 3: Choose the next action from evidence**

If the probe succeeds, proceed to Step 4. If it returns an authentication, quota, or missing-model error, stop and report that provider-side category. If it returns route-not-found or unsupported Structured Outputs, stop and create a separate Chat Completions fallback design; do not change transports inside this task.

- [ ] **Step 4: Start backend and frontend with the updated environment**

Start the Economics FastAPI service from the repository root on `127.0.0.1:8000`, and start the Vite development server from `economics/frontend` on `127.0.0.1:3010`. Use persistent background processes with hidden windows.

- [ ] **Step 5: Verify both local services**

Request `http://127.0.0.1:8000/docs` and `http://127.0.0.1:3010/`. Expected: HTTP 200 from both. Leave the full Question 3 essay submission to the user's manual test.
