# Economics Chinese Feedback and Result UX Design

## Goal

Make every successful Economics grading run show its recommended score
immediately, explain that score in Chinese, keep auditable English source quotes,
and restore the most recent result after a browser refresh.

## Feedback language

All model-authored explanations must be in Simplified Chinese:

- AO1+AO2 and AO3 rationales;
- strengths, limiting factors, and improvement actions;
- model-review issues and overall judgement explanations.

Verbatim student quotations remain in the essay's original language so the
teacher can locate them exactly. Mark-scheme references remain verbatim where
quoted, while surrounding explanations may use Chinese with the English
economic term in parentheses when it improves precision. The application must
not translate feedback in the browser; language is controlled in the grading
prompts so the structured result remains internally consistent.

## Result layout

The first result block must show:

- the recommended mark and maximum mark;
- confidence and whether teacher review is required;
- a short Chinese score explanation derived from the existing grading result.

AO evidence follows the score summary. Long consistency-review reasons move
below the score and are collapsed by default in a native disclosure control.
The interface must continue to label the score as an AI recommendation rather
than a final teacher mark. A low-confidence result still displays its score.

No new model call is introduced for the short explanation. The interface uses
the existing overall level, AO rationales, strengths, and limiting factors.

## Paper 4 result compatibility

The current frontend validator accepts only 8- and 12-mark allocations and
therefore rejects a valid 20-mark Paper 4 response after the backend has saved
it. The validator must accept the Cambridge Paper 4 allocation of AO1+AO2 out
of 14 and AO3 out of 6, require the two component marks to total 20, and retain
all existing identity, provenance, quote-grounding, and review-state checks.
This is the direct fix for the missing `17 / 20` result observed for
`9708/42/F/M/23`, question `3`.

## Recent-result restoration

After a successful marking response, the frontend stores only the returned
`runId` in local storage under a versioned Economics-specific key. It must not
store the essay, feedback payload, API key, hashes, or source text.

On application startup:

1. Read and strictly validate the stored run ID as a UUID.
2. Request the existing `GET /api/v1/economics/marking-runs/{run_id}` endpoint.
3. Run the response through the same strict `MarkingRun` validator used for a
   newly created result.
4. Restore the result when valid.
5. Remove the stored ID silently when the run is missing, corrupt, or rejected.

A restoration failure must not block source matching or a new grading run. The
restored result is read-only until the teacher enters or restores the exact
essay; teacher-review submission remains unavailable because the backend
requires the essay for identity validation. The UI must state this limitation.

## Components and boundaries

- `economics/grading/prompts.py` owns the language instructions sent to the
  model. It must explicitly distinguish Chinese explanations from verbatim
  English evidence.
- `economics/frontend/src/api/client.ts` owns retrieval and strict validation of
  a stored marking run.
- `economics/frontend/src/App.tsx` owns recent-run ID persistence and startup
  restoration state.
- `economics/frontend/src/components/MarkingResult.tsx` owns score-first layout,
  the short explanation, and collapsed review reasons.
- `economics/frontend/src/components/TeacherReview.tsx` receives a restored
  state flag and explains why a new teacher review requires the original essay.

## Error handling and privacy

- Never hide `awardedMark` merely because `needsReview` is true.
- Never persist the essay or complete grading response in browser storage.
- Treat restored API data as untrusted and validate it identically to a create
  response.
- Clear stale or malformed stored run IDs.
- Keep model/provider error details sanitized by the existing API boundary.
- The third-party relay continues to receive essay content during a new grading
  request; restoration itself sends only the run ID to the local backend.

## Testing

Backend grading tests will verify that prompts require Simplified Chinese
explanations while preserving verbatim student quotations and mark-scheme
references.

Frontend tests will verify:

- the score appears before long review reasons;
- valid 20-mark Paper 4 allocations are accepted and displayed;
- malformed 20-mark allocations remain rejected;
- low-confidence, review-required runs still show the score;
- review reasons are collapsed by default and can be expanded;
- only a valid run ID is persisted;
- a valid recent run is restored through the existing GET endpoint;
- malformed, missing, and rejected stored runs are cleared without blocking the
  workspace;
- restored results cannot submit teacher review without the original essay;
- newly created results retain the existing teacher-review workflow.

The complete Economics backend and frontend test suites must pass. A manual
local check will grade or load `9708/42/F/M/23`, question `3`, and confirm the
score is visible before expanding review details.

## Out of scope

- Translating the student's essay or verbatim evidence quotes.
- Persisting essays in the browser or backend.
- Treating the AI recommendation as the teacher's final mark.
- Adding user accounts or synchronising recent runs across devices.
- Restoring editable source and essay form state after refresh.
