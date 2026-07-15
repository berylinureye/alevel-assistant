# Economics A-Level Assistant MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver an independently runnable teacher-facing Cambridge 9708 essay-marking MVP with deterministic local QP/MS lookup, a minimal grading API, and a separate frontend matching the Mathematics product style.

**Architecture:** Create a self-contained `economics/` application with separate corpus, domain, grading, API, persistence, frontend, and tests. Reuse only subject-neutral runtime utilities from the repository. Pre-download and index QP/MS assets offline; resolve them by exact paper code and full question number at runtime.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, SQLite, httpx, PyMuPDF; React 19, TypeScript 6, Vite 8, Tailwind CSS 4; pytest.

## Global Constraints

- Keep the existing Mathematics application behavior and domain schemas unchanged.
- Put all new product code under `economics/`.
- Store raw PDFs under `economics/data/papers/` and exclude them from Git.
- Support Cambridge 9708 only in the MVP.
- Require manual paper code and full question number; do not implement automatic paper inference.
- Treat one multi-page student essay as one marking unit.
- Do not return a grounded score when an exact QP/MS source pack is unavailable.
- Preserve complete question identifiers such as `2(a)` and `2(b)`.
- Record source, parser, strategy, prompt, and model provenance on every result.

---

### Task 1: Scaffold the isolated Economics package and exact paper identifiers

**Files:**
- Create: `economics/README.md`
- Create: `economics/__init__.py`
- Create: `economics/domain/__init__.py`
- Create: `economics/domain/papers.py`
- Create: `economics/tests/test_paper_codes.py`
- Create: `economics/.gitignore`

**Interfaces:**
- Produces: `PaperCode.parse(value: str) -> PaperCode`, `PaperCode.canonical: str`, and `QuestionNumber.parse(value: str) -> QuestionNumber`.
- Guarantees: `QuestionNumber("2(a)") != QuestionNumber("2(b)")`.

- [ ] **Step 1: Write failing identifier tests**

```python
from economics.domain.papers import PaperCode, QuestionNumber

def test_parses_cambridge_paper_code():
    code = PaperCode.parse("9708/22/M/J/24")
    assert code.subject == "9708"
    assert code.year == 2024
    assert code.session == "s"
    assert code.paper == 2
    assert code.variant == 2
    assert code.canonical == "9708_s24_22"

def test_preserves_question_subparts():
    assert QuestionNumber.parse("2(a)").canonical == "2(a)"
    assert QuestionNumber.parse("2b").canonical == "2(b)"
    assert QuestionNumber.parse("2(a)") != QuestionNumber.parse("2(b)")
```

- [ ] **Step 2: Run the tests and confirm the missing module failure**

Run: `PYTHONPATH=. pytest -q economics/tests/test_paper_codes.py`

Expected: FAIL because `economics.domain.papers` does not exist.

- [ ] **Step 3: Implement immutable identifier models**

Implement strict parsing for Cambridge slash codes and deterministic filenames. Reject non-9708 subjects in the Economics package with a clear `ValueError`. Normalise `MJ`, `ON`, and `FM` sessions to `s`, `w`, and `m`.

- [ ] **Step 4: Run the identifier tests**

Run: `PYTHONPATH=. pytest -q economics/tests/test_paper_codes.py`

Expected: PASS.

### Task 2: Build the 9708 downloader and paired corpus manifest

**Files:**
- Create: `economics/corpus/__init__.py`
- Create: `economics/corpus/config.py`
- Create: `economics/corpus/crawler.py`
- Create: `economics/corpus/manifest.py`
- Create: `economics/tests/test_corpus_manifest.py`
- Modify: `economics/.gitignore`

**Interfaces:**
- Consumes: `PaperCode` from Task 1.
- Produces: `PaperAsset`, `generate_candidates(...)`, `download_corpus(...)`, and `build_manifest(root: Path) -> list[PaperAsset]`.

- [ ] **Step 1: Write failing manifest tests using temporary QP/MS files**

```python
def test_manifest_pairs_question_paper_and_mark_scheme(tmp_path):
    paper_dir = tmp_path / "9708" / "2024"
    paper_dir.mkdir(parents=True)
    (paper_dir / "9708_s24_qp_22.pdf").write_bytes(b"%PDF-fixture")
    (paper_dir / "9708_s24_ms_22.pdf").write_bytes(b"%PDF-fixture")
    rows = build_manifest(tmp_path)
    assert len(rows) == 1
    assert rows[0].paper_code.canonical == "9708_s24_22"
    assert rows[0].qp_path.name.endswith("_qp_22.pdf")
    assert rows[0].ms_path.name.endswith("_ms_22.pdf")
```

- [ ] **Step 2: Run the test and confirm failure**

Run: `PYTHONPATH=. pytest -q economics/tests/test_corpus_manifest.py`

Expected: FAIL because the corpus modules do not exist.

- [ ] **Step 3: Implement source configuration, polite downloader, and manifest pairing**

Use the deterministic source pattern `https://cie.fraft.cn/obj/Common/Fetch/redir/{filename}.pdf`, configurable request delay, bounded concurrency, retries for transient errors, PDF signature validation, existing-file skips, and SHA-256 hashes. Default to papers 1-4 and variants 1-3 while allowing CLI overrides.

- [ ] **Step 4: Run corpus unit tests**

Run: `PYTHONPATH=. pytest -q economics/tests/test_corpus_manifest.py economics/tests/test_paper_codes.py`

Expected: PASS without network access.

- [ ] **Step 5: Smoke-test one known candidate without committing the PDF**

Run: `python -m economics.corpus.crawler --year-start 24 --year-end 24 --sessions s --papers 2 --variants 2 --types qp ms`

Expected: valid PDFs saved under `economics/data/papers/9708/2024/`, or a clear source-not-found result.

### Task 3: Add Economics-specific question and mark-scheme extraction

**Files:**
- Create: `economics/corpus/extract.py`
- Create: `economics/corpus/repository.py`
- Create: `economics/domain/sources.py`
- Create: `economics/tests/fixtures/mark_scheme_excerpt.txt`
- Create: `economics/tests/test_source_extraction.py`

**Interfaces:**
- Consumes: paired `PaperAsset` records from Task 2.
- Produces: `QuestionSourcePack`, `extract_question_blocks(text: str)`, `extract_mark_scheme_blocks(text: str)`, `CorpusRepository.resolve(paper_code, question_number)`.

- [ ] **Step 1: Write failing tests for `2(a)`/`2(b)` extraction and lookup**

```python
def test_economics_blocks_keep_subparts_separate(mark_scheme_text):
    blocks = extract_mark_scheme_blocks(mark_scheme_text)
    assert "2(a)" in blocks
    assert "2(b)" in blocks
    assert blocks["2(a)"] != blocks["2(b)"]
```

- [ ] **Step 2: Run the extraction tests and confirm failure**

Run: `PYTHONPATH=. pytest -q economics/tests/test_source_extraction.py`

Expected: FAIL because extraction and repository modules do not exist.

- [ ] **Step 3: Implement Economics-aware parsing and SQLite persistence**

Recognise full question tokens, `Table A`, `Table B`, `AO1`, `AO2`, `AO3`, `Level`, `Indicative content`, `Guidance`, and `Accept all valid responses`. Persist the raw source block, page references when available, extraction confidence, verification status, and parser version. Never use the Mathematics M/A/B token heuristic.

- [ ] **Step 4: Run extraction and repository tests**

Run: `PYTHONPATH=. pytest -q economics/tests/test_source_extraction.py`

Expected: PASS.

### Task 4: Create the independent Economics API and deterministic resolve endpoint

**Files:**
- Create: `economics/api/__init__.py`
- Create: `economics/api/app.py`
- Create: `economics/api/routes.py`
- Create: `economics/api/schemas.py`
- Create: `economics/tests/test_resolve_api.py`

**Interfaces:**
- Consumes: `CorpusRepository.resolve(...)` from Task 3.
- Produces: `GET /api/v1/economics/papers/resolve?paper_code=...&question_number=...`.

- [ ] **Step 1: Write failing FastAPI tests for success and structured failures**

Cover exact match, unknown paper, missing MS, unknown question number, and unverified source-pack responses. Assert the response returns provenance and available question numbers where useful.

- [ ] **Step 2: Run the API tests and confirm failure**

Run: `PYTHONPATH=. pytest -q economics/tests/test_resolve_api.py`

Expected: FAIL because the Economics API app does not exist.

- [ ] **Step 3: Implement the standalone FastAPI app and injected repository dependency**

Keep the application independently runnable with `uvicorn economics.api.app:app`. Do not include existing Mathematics routers.

- [ ] **Step 4: Run resolve API tests**

Run: `PYTHONPATH=. pytest -q economics/tests/test_resolve_api.py`

Expected: PASS.

### Task 5: Implement evidence-first grading contracts and marking runs

**Files:**
- Create: `economics/grading/__init__.py`
- Create: `economics/grading/models.py`
- Create: `economics/grading/prompts.py`
- Create: `economics/grading/service.py`
- Create: `economics/persistence.py`
- Create: `economics/tests/test_grading_service.py`
- Create: `economics/tests/test_marking_api.py`
- Modify: `economics/api/routes.py`
- Modify: `economics/api/schemas.py`

**Interfaces:**
- Consumes: a verified `QuestionSourcePack`, essay text, and a strategy version.
- Produces: `EssayGrade`, `POST /api/v1/economics/marking-runs`, `GET /api/v1/economics/marking-runs/{run_id}`, and teacher review persistence.

- [ ] **Step 1: Write failing service tests with a fake model client**

Assert that evidence extraction runs before scoring, every AO judgement includes student-text evidence, grounded grading refuses a missing source pack, and inconsistent review sets `needs_review=true`.

- [ ] **Step 2: Run grading tests and confirm failure**

Run: `PYTHONPATH=. pytest -q economics/tests/test_grading_service.py economics/tests/test_marking_api.py`

Expected: FAIL because grading contracts and endpoints do not exist.

- [ ] **Step 3: Implement a three-pass grading service**

Pass 1 extracts claims, chains of analysis, contextual application, evaluation, judgement, and diagram references without assigning a score. Pass 2 applies the official and question-specific rubric using best-fit levels. Pass 3 validates evidence, level/mark consistency, provenance, and uncertainty. Use an injected model client so tests remain deterministic.

Preserve the exact scoring components printed in the resolved MS. In the
approved 2024 sample, 8-mark questions use AO1/AO2/AO3 as 3/3/2, while 12-mark
questions combine AO1+AO2 out of 8 and AO3 out of 4; never fabricate a separate
AO1/AO2 split for the latter.

- [ ] **Step 4: Persist immutable run provenance and teacher overrides**

Store paper/source IDs, essay text hash, OCR status, strategy version, prompt version, model version, raw structured outputs, final result, and append-only teacher review records in `economics/data/economics.db`.

- [ ] **Step 5: Run grading and API tests**

Run: `PYTHONPATH=. pytest -q economics/tests/test_grading_service.py economics/tests/test_marking_api.py`

Expected: PASS.

### Task 6: Build the separate Economics teacher frontend

**Files:**
- Create: `economics/frontend/package.json`
- Create: `economics/frontend/index.html`
- Create: `economics/frontend/tsconfig.json`
- Create: `economics/frontend/vite.config.ts`
- Create: `economics/frontend/src/main.tsx`
- Create: `economics/frontend/src/App.tsx`
- Create: `economics/frontend/src/index.css`
- Create: `economics/frontend/src/api/client.ts`
- Create: `economics/frontend/src/types.ts`
- Create: `economics/frontend/src/components/PaperLookup.tsx`
- Create: `economics/frontend/src/components/EssayInput.tsx`
- Create: `economics/frontend/src/components/MarkingResult.tsx`
- Create: `economics/frontend/src/components/TeacherReview.tsx`

**Interfaces:**
- Consumes: resolve and marking APIs from Tasks 4-5.
- Produces: an independently runnable Vite app under `economics/frontend`.

- [ ] **Step 1: Scaffold the independent Vite/React application and API types**

Use the existing Mathematics visual language without importing Mathematics domain components. Define explicit loading, match-confirmation, source-error, grading, review-required, and completed states.

- [ ] **Step 2: Implement the paper lookup vertical slice**

The teacher enters paper code and full question number, resolves the source pack, and sees question text, maximum mark, source status, and QP/MS provenance before essay submission is enabled.

- [ ] **Step 3: Implement essay input, result evidence, and teacher override**

Support pasted essay text first. Keep image/PDF upload visibly planned in the UI only when the corresponding OCR API is implemented; do not silently accept unused files.

- [ ] **Step 4: Build the frontend**

Run: `cd economics/frontend && npm install && npm run build`

Expected: TypeScript and Vite build succeed.

### Task 7: Add essay-page OCR and confirmation

**Files:**
- Create: `economics/intake/__init__.py`
- Create: `economics/intake/ocr.py`
- Create: `economics/tests/test_essay_intake.py`
- Modify: `economics/api/routes.py`
- Modify: `economics/api/schemas.py`
- Modify: `economics/frontend/src/components/EssayInput.tsx`

**Interfaces:**
- Produces: ordered multi-page essay transcription with per-page confidence and an explicit teacher-confirmed text field.

- [ ] **Step 1: Write failing intake tests for page order and low-confidence confirmation**

Use a fake OCR client. Assert page order is stable and low-confidence text cannot be graded until corrected or explicitly confirmed.

- [ ] **Step 2: Implement the minimal upload/OCR endpoint**

Reuse only subject-neutral image/PDF conversion utilities. Treat all uploaded pages as one essay and do not invoke Mathematics segmentation.

- [ ] **Step 3: Connect the confirmation UI and run tests/build**

Run: `PYTHONPATH=. pytest -q economics/tests/test_essay_intake.py && cd economics/frontend && npm run build`

Expected: PASS.

### Task 8: Crawl, index, audit, and verify the MVP end to end

**Files:**
- Create: `economics/corpus/audit.py`
- Create: `economics/tests/test_corpus_audit.py`
- Modify: `economics/README.md`

**Interfaces:**
- Produces: machine-readable coverage for downloaded QP/MS pairs and extracted source packs.

- [ ] **Step 1: Add corpus audit tests and implementation**

Report candidate count, valid PDFs, QP/MS pairs, extraction coverage, verified source packs, missing assets, duplicate full question identifiers, and checksum conflicts.

- [ ] **Step 2: Keep the broad crawl paused and validate the approved sample pair**

Do not start the historical crawl until the user explicitly approves it after
reviewing extraction and grading quality. For the MVP validation, use only the
already-downloaded `9708_s24_22` QP/MS pair.

Expected: exactly one local QP/MS pair is enough to exercise indexing, lookup,
grading, provenance, and the audit report. The resumable crawler remains ready
but idle.

- [ ] **Step 3: Run all Economics tests and both frontend builds**

Run: `PYTHONPATH=. pytest -q economics/tests`

Run: `cd economics/frontend && npm run build`

Run: `cd frontend && npm run build`

Expected: all commands pass.

- [ ] **Step 4: Run targeted Mathematics regressions**

Run: `PYTHONPATH=. pytest -q test/test_paper_resolver.py test/test_pipeline_mark_scheme.py test/test_pastpaper_matcher.py`

Expected: existing Mathematics tests pass unchanged.

- [ ] **Step 5: Manually verify the teacher workflow**

Resolve an indexed 9708 paper and question, paste a fixture essay, confirm that grading uses the exact MS source pack, inspect evidence/provenance, apply a teacher override, and confirm the original AI result remains auditable.

## Execution Choice

The user chose to continue in the current Codex task. Execute this plan with subagents inside the current task so the product context is preserved while corpus, backend, and frontend work remain independently reviewable.
