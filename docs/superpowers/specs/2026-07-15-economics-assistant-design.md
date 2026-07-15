# Economics A-Level Assistant Design

## Goal

Build a teacher-facing Cambridge 9708 Economics essay-marking application inside this repository while keeping it independently runnable, testable, and deployable from the existing Mathematics application.

## Confirmed Product Scope

- The first supported workflow is one essay at a time.
- A teacher manually enters a paper code and full question number, for example `9708/22/M/J/24` and `2(b)`.
- The system resolves the exact local question paper and mark scheme before accepting a grounded grade.
- The teacher can paste an essay or upload essay pages. OCR text is shown for confirmation before grading when image input is used.
- The result includes the awarded mark, level, AO judgements, student-text evidence, limiting factors, improvement actions, confidence, and provenance.
- A teacher can override the mark and record a review reason.

## Isolation Boundary

The new application lives under `economics/` and owns its frontend, API, domain models, corpus, grading prompts, persistence, tests, and runtime configuration.

It may reuse only subject-neutral infrastructure from the repository: model clients, image/PDF utilities, JSON repair, logging, and transport patterns. It must not import the Mathematics grader, Mathematics schemas, verifiers, taxonomy, practice recommender, or Mathematics UI components.

Raw Economics PDFs live under `economics/data/papers/` and remain ignored by Git. Economics metadata and marking runs use an Economics-specific SQLite database.

## Runtime Flow

```text
paper code + full question number
  -> deterministic corpus lookup
  -> verified QuestionSourcePack
  -> student essay text / confirmed OCR
  -> active StrategyBundle
  -> evidence extraction
  -> AO and best-fit level judgement
  -> consistency review
  -> teacher-facing result and optional override
```

The model never searches the corpus by semantic guess when an exact paper code is available. It receives only the resolved question, the relevant question-level mark-scheme block, the active strategy, and the current student response.

## Corpus Design

The crawler downloads Cambridge 9708 question papers and mark schemes from the same deterministic filename source already used by the Mathematics crawler. Files are paired by:

```text
subject + year + session + paper number + variant
```

Question-level records preserve the complete identifier, including subparts such as `2(a)` and `2(b)`. Each extracted source pack records:

- question text and maximum mark;
- question-paper page range;
- generic AO/level descriptors;
- question-specific indicative content and guidance;
- mark-scheme page range;
- source file hashes;
- parser version, confidence, and verification status.

Parsing occurs offline and is cached. Runtime parsing is only a fallback for a missing source pack and must create a reviewable cached record before grading.

## Grading Strategy Design

Static, versioned strategy content includes the official positive-marking/best-fit process, reviewed teacher rules, output schema, confidence policy, and a small set of approved boundary examples.

The first pass is score-blind evidence extraction. Scoring preserves the exact
assessment-objective grouping printed in the resolved mark scheme: current
8-mark questions use AO1/AO2/AO3 components, while current 12-mark questions
use a joint AO1+AO2 component plus AO3. The system must not invent a separate
AO1/AO2 mark split where Cambridge supplies only a combined allocation.

Dynamic runtime context includes the resolved question, the relevant mark-scheme block, an optional matching examiner-report block, and the current student response.

Teacher materials follow an offline publication workflow:

```text
source materials -> anonymise -> extract candidate rules -> teacher review
-> gold-set evaluation -> immutable StrategyBundle release -> runtime use
```

Production feedback never silently edits the active strategy. Disputed cases enter a candidate queue and require a reviewed new release.

## Minimal Teacher Frontend

The new frontend keeps the visual language of the Mathematics app: white/slate surfaces, restrained blue primary actions, semantic status colours, compact cards, and explicit confidence/review states.

It contains:

1. A marking workspace with paper-code lookup, question preview, mark-scheme provenance, essay input/upload, OCR confirmation, and submit action.
2. A result workspace with score/level, AO evidence, strengths, limiting factors, improvement actions, provenance, and teacher override.

Student dashboards, practice recommendations, open chat, and teacher videos are intentionally excluded from this first release.

## Minimal Backend

The backend exposes:

- `GET /api/v1/economics/papers/resolve`
- `POST /api/v1/economics/marking-runs`
- `GET /api/v1/economics/marking-runs/{run_id}`
- `POST /api/v1/economics/marking-runs/{run_id}/teacher-review`

It does not include Mathematics question segmentation, Mathematics type classification, deterministic Mathematics verifiers, formula lookup, practice orchestration, automatic paper inference, or multi-question fast-batch grading.

## Failure Behaviour

- Unknown paper code: return a structured `paper_not_found` response and do not grade.
- Missing QP/MS pair: return `source_incomplete` and identify the missing asset.
- Unknown full question number: return available question numbers for the resolved paper.
- Unverified or low-confidence source extraction: allow teacher preview but require explicit confirmation and mark the run for review.
- OCR uncertainty or missing pages: require corrected text before grounded grading.
- Grading inconsistency: return the evidence and `needs_review=true` instead of a falsely precise mark.

## Quality Gates

- Supported paper-code and question-number lookups are deterministic and exact.
- `2(a)` and `2(b)` never collide.
- Every awarded judgement cites student text and a rubric source.
- Every result records paper, mark scheme, parser, strategy, prompt, and model versions.
- New strategy releases pass a held-out teacher-marked regression set.
- Existing Mathematics tests and frontend build remain unchanged and passing.

## Data and Rights

Raw third-party PDFs stay local or in private object storage. Only metadata, parsers, tests, and rights-safe fixtures are committed. Before any public distribution, the corpus source and redistribution terms must be reviewed separately.
