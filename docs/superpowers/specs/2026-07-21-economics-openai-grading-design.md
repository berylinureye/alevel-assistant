# Economics OpenAI Grading Integration Design

## Goal

Connect the standalone Cambridge 9708 Economics assistant to the official
OpenAI Responses API so a teacher can grade a confirmed essay from the local
web application. The default model is `gpt-5.6-luna`, with an environment
variable override.

This change must preserve the existing evidence-first, three-pass grading
pipeline and its source-integrity checks. It must not couple Economics to the
Mathematics model router.

## Configuration

The repository-root `.env` file supplies local secrets and model settings:

```env
OPENAI_API_KEY=
ECONOMICS_OPENAI_MODEL=gpt-5.6-luna
```

The API key is required for real grading and must never be committed, returned
by an API response, or written to logs. If the key is missing, the current
structured `503 model_not_configured` response remains unchanged. An invalid
model name, authentication failure, timeout, rate limit, or provider failure
must produce a sanitized grading error without exposing request content or
credentials.

## Architecture

Add an Economics-owned `OpenAIStructuredModelClient` that implements the
existing `StructuredModelClient` protocol. The client is the only component
that knows about the OpenAI SDK and Responses API. `GradingService` continues
to call the protocol three times and remains provider-independent.

At application startup, the Economics application factory loads the local
environment configuration. When `OPENAI_API_KEY` is non-empty, it creates the
OpenAI client and injects `GradingService(client)` into the existing app state.
Explicit dependency injection used by tests continues to take precedence. If
the key is absent, no client is constructed.

The default model identifier is `gpt-5.6-luna`. A non-empty
`ECONOMICS_OPENAI_MODEL` overrides it, allowing later model evaluation without
code changes.

## Request and Response Flow

The existing pipeline remains authoritative:

1. The resolver locks the exact QP/MS source pack and checks the source
   fingerprint.
2. The teacher confirms unverified extracted source text.
3. `GradingService` performs its evidence, rubric, and review passes.
4. For each pass, the OpenAI client sends the existing prompt through the
   Responses API and requests output matching that pass's Pydantic JSON schema.
5. The client validates the returned structured payload against the requested
   model type before returning it to `GradingService`.
6. Existing deterministic checks validate AO allocation, marks, quotations,
   provenance, privacy constraints, and review consistency before persistence.

No conversational state is shared between passes. Each call is independently
grounded in the complete prompt assembled by the existing grading pipeline.
Provider-side response storage is disabled where supported by the API request.

## OpenAI Client Behavior

The client uses the official Python SDK and the Responses API. It exposes the
configured model identifier through `model_version` and implements the
protocol's generic `generate(prompt, output_type)` operation.

For every generation:

- use the requested Pydantic schema as a strict structured-output contract;
- use a bounded request timeout;
- avoid tools, browsing, file access, and unrelated model capabilities;
- disable provider-side response storage;
- return only the validated Pydantic object;
- convert missing, refused, incomplete, or invalid structured output into the
  existing model-output failure path.

The initial integration uses the model's standard reasoning behavior. Model
quality, latency, and cost tuning are outside this change and should be based
on representative teacher-reviewed essays.

## Privacy and Error Handling

The Essay and source text are transmitted to OpenAI only when the teacher
clicks the grading action after source confirmation. They are not printed or
persisted by the adapter. Existing application storage continues to retain
only the Essay hash and counts.

Errors exposed to the frontend remain deliberately coarse:

- missing key: `503 model_not_configured`;
- invalid model output: `502 invalid_model_output`;
- authentication, timeout, rate-limit, network, or provider error:
  `502 grading_model_failed`.

Detailed provider exceptions may be chained internally for diagnostics, but
their messages must not be copied into HTTP responses or logs by this feature.

## Dependencies and Environment Loading

Add the official `openai` Python package to the backend dependency definition.
Use the project's existing environment-loading mechanism if one is already
active at process startup; otherwise add a small explicit dotenv load at the
Economics composition boundary. Do not add secret values to `.env.example`;
add only empty Economics/OpenAI variable declarations and explanatory comments.

## Testing

Implementation follows test-driven development and includes:

- adapter tests proving model selection, schema forwarding, disabled storage,
  timeout configuration, validated output, and sanitized failures;
- application-factory tests proving missing-key behavior, environment-backed
  construction, and precedence of explicit injected services;
- API tests proving the current `model_not_configured` behavior is preserved;
- an integration test using a fake OpenAI SDK transport, never a paid network
  request;
- the existing Economics backend test suite and frontend build/tests.

After local configuration, manual acceptance uses
`9708/42/F/M/23`, Question `3`, a teacher-provided Essay, and confirms that a
complete evidence-first grading result is returned and stored without Essay
text persistence.

## Out of Scope

- committing or collecting the user's API key;
- changing the three-pass grading prompts or AO rules;
- adding a model picker to the UI;
- streaming partial grading output;
- automatic retries that could unexpectedly multiply paid requests;
- sharing the Mathematics provider router;
- production deployment or centralized secret management.
