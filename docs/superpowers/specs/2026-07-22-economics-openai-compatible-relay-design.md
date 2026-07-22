# Economics OpenAI-Compatible Relay Design

## Goal

Allow the standalone Economics grading assistant to use an OpenAI-compatible
relay without weakening its existing structured grading validation or exposing
credentials and student essays in diagnostics.

The initial relay is ViVi API, using `https://api.viviai.cc/v1` and the model
identifier `gpt-5.6-luna`.

## Configuration

The repository-root `.env` remains the only local configuration source:

```env
OPENAI_API_KEY=
ECONOMICS_OPENAI_BASE_URL=https://api.viviai.cc/v1
ECONOMICS_OPENAI_MODEL=gpt-5.6-luna
```

`OPENAI_API_KEY` is required for grading. `ECONOMICS_OPENAI_BASE_URL` is
optional: when absent, the official OpenAI endpoint is used, preserving current
behavior. The base URL must be an absolute HTTPS URL. Local HTTP endpoints may
be permitted only for loopback development if a later requirement needs them;
that exception is outside this change.

## Architecture and data flow

`openai_client_from_environment` will validate the optional base URL and pass
it to the OpenAI SDK when constructing the client. The existing
`OpenAIStructuredModelClient` remains responsible for grading-stage calls and
Pydantic validation.

The first compatibility path continues to use the Responses API with
Structured Outputs:

1. Load the key, optional base URL, and model from the repository-root `.env`.
2. Construct the SDK client with retries disabled and the configured endpoint.
3. Send each grading-stage prompt through `responses.parse`.
4. Accept only an instance of the expected response model.

No API key, complete essay, or complete provider response is persisted or
logged.

## Compatibility decision

After the configurable endpoint is implemented, a minimal paid probe will test
authentication, model access, and Responses API support in that order.

If ViVi supports `responses.parse`, no second transport will be added. If the
provider explicitly rejects the Responses endpoint or Structured Outputs, a
separate follow-up design will add a Chat Completions adapter that requests JSON
and validates it against the same Pydantic models. This fallback is deliberately
not implemented speculatively because it changes response parsing and failure
behavior.

## Error handling and security

- Invalid or missing configuration fails before sending an essay.
- Provider authentication, quota, missing-model, timeout, and unsupported-route
  failures remain sanitized at the HTTP boundary.
- Diagnostic probes report only status, provider error category, and a redacted
  message.
- `.env` remains ignored by Git and is never included in commits.
- The relay operator receives submitted grading content; this is an explicit
  privacy consequence of choosing a third-party relay.

## Testing

Automated tests will verify:

- official OpenAI behavior is unchanged when the base URL is absent;
- a valid HTTPS relay URL is forwarded to the SDK;
- unsafe, malformed, or credential-bearing URLs are rejected;
- whitespace handling and the configured model remain deterministic;
- no real network request is made by the test suite.

After automated tests pass, one minimal live probe will verify the configured
ViVi endpoint. A full essay grading request will be left to the user's manual
test unless the user separately authorizes it.

## Out of scope

- Supporting arbitrary non-OpenAI protocols.
- Automatically discovering a provider's model list.
- Committing credentials or adding credentials to the browser UI.
- Adding Chat Completions fallback before evidence shows it is required.
