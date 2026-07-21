# Economics Local Paper Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a teacher select one Cambridge 9708 Question Paper PDF and its Mark Scheme in the Economics web app, preview the detected identity, safely install and index the pair, and resolve imported questions on Windows.

**Architecture:** A focused corpus import service validates and stages two uploaded PDFs, then transactionally installs canonical files and delegates extraction/indexing to `CorpusRepository`. Two Economics API routes expose preview and confirmation, while a dedicated React component integrates the flow into `PaperLookup`. Platform-specific secure snapshot readers preserve the Unix no-follow path and add a Windows containment/reparse-point path.

**Tech Stack:** Python 3.12, FastAPI multipart uploads, Pydantic 2, PyMuPDF, SQLite, React 19, TypeScript 6, Vitest, Testing Library, pytest.

## Global Constraints

- Accept only Cambridge subject `9708`, Papers 1-4, variants 1-3, sessions `m`, `s`, or `w`.
- Accept exactly one QP and one MS; upload order may be reversed.
- Each PDF is limited to 25 MiB; preview multipart requests are limited to 50 MiB plus 64 KiB overhead.
- All non-preview API endpoints retain the existing 128 KiB request-body limit.
- Preview entries expire after 10 minutes; keep at most four entries and at most 100 MiB of staged bytes.
- Duplicate download suffixes such as ` (1)` and surrounding whitespace may be normalised only when the resulting identity is unambiguous.
- Never overwrite an existing canonical PDF with different bytes.
- Imported source packs start as `unverified`.
- Never persist client paths or expose server paths, PDF contents, unknown hashes, or stack traces in errors.
- Unix must retain directory-FD plus `O_NOFOLLOW` checks; Windows must reject symlinks, junctions, reparse points, special files, and paths outside the corpus root.
- Do not commit raw past-paper PDFs, generated SQLite files, staging files, or local secrets.

## File Map

- Create `economics/corpus/import_service.py`: filename parsing, PDF validation, bounded staging, preview models, transactional install and rollback.
- Modify `economics/corpus/repository.py`: platform-compatible bounded secure snapshot reading and atomic index replacement support.
- Create `economics/tests/test_local_import.py`: importer unit and transaction tests.
- Modify `economics/tests/test_resolve_api.py`: Windows-safe resolve regression.
- Modify `economics/api/schemas.py`: import confirmation and response contracts.
- Modify `economics/api/routes.py`: preview/confirm endpoints and safe error translation.
- Modify `economics/api/app.py`: inject the import service and apply a route-aware body limit.
- Create `economics/tests/test_import_api.py`: multipart API, limits, expiry and response tests.
- Modify `economics/frontend/src/types.ts`: preview and confirmation types.
- Modify `economics/frontend/src/api/client.ts`: multipart preview and JSON confirmation clients with strict response validation.
- Modify `economics/frontend/src/api/client.test.ts`: import response and error validation tests.
- Create `economics/frontend/src/components/PaperImport.tsx`: two-file import UI.
- Create `economics/frontend/src/components/PaperImport.test.tsx`: component interaction tests.
- Modify `economics/frontend/src/components/PaperLookup.tsx`: host import UI and accept imported paper/question defaults.
- Modify `economics/frontend/src/App.tsx`: coordinate import success with lookup state.
- Modify `economics/frontend/src/App.test.tsx`: end-to-end UI state regression.
- Modify `economics/README.md`: local import usage and Windows behavior.

---

### Task 1: Platform-Compatible Secure Corpus Reads

**Files:**
- Modify: `economics/corpus/repository.py`
- Test: `economics/tests/test_source_extraction.py`
- Test: `economics/tests/test_resolve_api.py`

**Interfaces:**
- Consumes: canonical `corpus_root / "9708" / <year> / <filename>` paths.
- Produces: `_read_secure_snapshot(corpus_root: Path, *, year: int, filename: str) -> bytes`.
- Preserves: `_read_nofollow_snapshot(...)` as the Unix implementation.

- [ ] **Step 1: Write failing platform-dispatch and Windows containment tests**

Add tests that patch `repository.os.name` and the concrete readers rather than requiring a second OS:

```python
def test_secure_snapshot_dispatches_to_windows_reader(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(repository.os, "name", "nt")
    monkeypatch.setattr(
        repository,
        "_read_windows_snapshot",
        lambda root, *, year, filename: seen.update(
            root=root, year=year, filename=filename
        ) or b"%PDF-fixture",
    )
    assert repository._read_secure_snapshot(
        tmp_path, year=2023, filename="9708_m23_qp_42.pdf"
    ) == b"%PDF-fixture"
    assert seen == {
        "root": tmp_path,
        "year": 2023,
        "filename": "9708_m23_qp_42.pdf",
    }


def test_windows_snapshot_rejects_path_outside_root(tmp_path):
    root = tmp_path / "corpus"
    root.mkdir()
    with pytest.raises(ValueError, match="outside canonical corpus root"):
        repository._read_windows_snapshot(
            root, year=2023, filename="..\\outside.pdf"
        )
```

- [ ] **Step 2: Run the new tests and verify the missing interface failure**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_source_extraction.py -k "secure_snapshot or windows_snapshot"
```

Expected: FAIL because `_read_secure_snapshot` and `_read_windows_snapshot` do not exist.

- [ ] **Step 3: Implement the dispatcher and Windows reader**

In `repository.py`, add a Windows file-attribute check and bounded read:

```python
_WINDOWS_REPARSE_POINT = 0x400


def _read_windows_snapshot(
    corpus_root: Path, *, year: int, filename: str
) -> bytes:
    root = Path(corpus_root).resolve(strict=True)
    subject = root / "9708"
    year_dir = subject / str(year)
    candidate = year_dir / filename

    if Path(filename).name != filename:
        raise ValueError("asset path is outside canonical corpus root")
    for directory in (root, subject, year_dir):
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError("unsafe or symlinked corpus directory")
        if directory.stat(follow_symlinks=False).st_file_attributes & _WINDOWS_REPARSE_POINT:
            raise ValueError("unsafe reparse-point corpus directory")

    resolved = candidate.resolve(strict=True)
    if resolved.parent != year_dir.resolve(strict=True):
        raise ValueError("asset path is outside canonical corpus root")
    stat_result = candidate.stat(follow_symlinks=False)
    if (
        candidate.is_symlink()
        or not stat.S_ISREG(stat_result.st_mode)
        or stat_result.st_file_attributes & _WINDOWS_REPARSE_POINT
    ):
        raise ValueError("unsafe non-regular corpus asset")

    with candidate.open("rb") as handle:
        snapshot = handle.read(_MAX_PDF_BYTES + 1)
    if len(snapshot) > _MAX_PDF_BYTES:
        raise ValueError("corpus PDF exceeds the maximum supported size")
    if not snapshot.startswith(b"%PDF-"):
        raise ValueError("corpus asset is not a PDF")
    return snapshot


def _read_secure_snapshot(
    corpus_root: Path, *, year: int, filename: str
) -> bytes:
    reader = _read_windows_snapshot if os.name == "nt" else _read_nofollow_snapshot
    return reader(corpus_root, year=year, filename=filename)
```

Use `getattr(stat_result, "st_file_attributes", 0)` in the final code so tests also run on non-Windows hosts. Replace calls in `_asset_snapshots()` and `current_asset_hashes()` with `_read_secure_snapshot()`.

- [ ] **Step 4: Add a resolve regression using safe canonical files**

```python
def test_resolve_uses_platform_secure_reader(monkeypatch, tmp_path):
    repository = _repository(tmp_path)
    pack = _source_pack()
    repository.save(pack)
    _write_assets(repository)
    monkeypatch.setattr(
        repository_module,
        "_read_secure_snapshot",
        lambda root, *, year, filename: (
            QP_BYTES if "_qp_" in filename else MS_BYTES
        ),
    )
    response = _resolve(_client(repository))
    assert response.status_code == 200
```

- [ ] **Step 5: Run focused repository and resolver tests**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_source_extraction.py economics/tests/test_resolve_api.py
```

Expected: platform-reader tests pass; pre-existing true symlink tests may skip on Windows without Developer Mode, but no test fails with `integrity_unavailable`.

- [ ] **Step 6: Commit**

```powershell
git add economics/corpus/repository.py economics/tests/test_source_extraction.py economics/tests/test_resolve_api.py
git commit -m "fix: support secure economics corpus reads on windows"
```

---

### Task 2: Import Identity, PDF Validation, and Bounded Preview Staging

**Files:**
- Create: `economics/corpus/import_service.py`
- Create: `economics/tests/test_local_import.py`

**Interfaces:**
- Produces: `ImportPreview`, `ImportResult`, `ImportFailure`, `CorpusImportService`.
- Produces: `CorpusImportService.preview(files: tuple[UploadedPaper, UploadedPaper], *, now: float | None = None) -> ImportPreview`.
- Produces: `CorpusImportService.confirm(token: str, *, now: float | None = None) -> ImportResult`.
- `UploadedPaper` fields: `filename: str`, `data: bytes`.

- [ ] **Step 1: Write failing filename and pair-validation tests**

```python
def test_preview_normalises_duplicate_suffix_and_reversed_order(tmp_path):
    service = _service(tmp_path)
    preview = service.preview((
        UploadedPaper(" 9708_m23_ms_42 (1).pdf ", VALID_MS),
        UploadedPaper("9708_m23_qp_42.pdf", VALID_QP),
    ), now=100.0)
    assert preview.paper_code == "9708/42/F/M/23"
    assert preview.paper_canonical == "9708_m23_42"
    assert preview.qp_filename == "9708_m23_qp_42.pdf"
    assert preview.ms_filename == "9708_m23_ms_42.pdf"


def test_preview_rejects_mismatched_pair(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(ImportFailure) as caught:
        service.preview((
            UploadedPaper("9708_m23_qp_42.pdf", VALID_QP),
            UploadedPaper("9708_s23_ms_42.pdf", VALID_MS),
        ))
    assert caught.value.code == "source_mismatch"
```

- [ ] **Step 2: Run tests and verify they fail because the module is absent**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_local_import.py -k preview
```

Expected: collection error for `economics.corpus.import_service`.

- [ ] **Step 3: Implement strict identity parsing and PDF validation**

Create frozen value objects and use this canonical regex:

```python
_UPLOAD_NAME = re.compile(
    r"^9708_(?P<session>[swm])(?P<year>[0-9]{2})_"
    r"(?P<kind>qp|ms)_(?P<paper>[1-4])(?P<variant>[1-3])"
    r"(?: \([1-9][0-9]*\))?\.pdf$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class UploadedPaper:
    filename: str
    data: bytes


@dataclass(frozen=True)
class ImportPreview:
    token: str
    paper_code: str
    paper_canonical: str
    qp_filename: str
    ms_filename: str
    expires_at: float


class ImportFailure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
```

Validate exact `bytes`, non-empty content, `len(data) <= 25 * 1024 * 1024`, `%PDF-`, and `pymupdf.open(stream=data, filetype="pdf").is_pdf`. Convert session codes to `M/J`, `O/N`, or `F/M` for `paper_code`.

- [ ] **Step 4: Write failing expiry, one-time token, count, and byte-bound tests**

```python
def test_preview_expires_after_ten_minutes(tmp_path):
    service = _service(tmp_path)
    preview = _valid_preview(service, now=100.0)
    with pytest.raises(ImportFailure) as caught:
        service.confirm(preview.token, now=700.1)
    assert caught.value.code == "import_expired"


def test_staging_evicts_oldest_entry_at_four_entries(tmp_path):
    service = _service(tmp_path)
    previews = [_valid_preview(service, now=float(i)) for i in range(5)]
    with pytest.raises(ImportFailure) as caught:
        service.confirm(previews[0].token, now=5.0)
    assert caught.value.code == "import_expired"
```

- [ ] **Step 5: Implement locked bounded staging**

Use `OrderedDict[str, _StagedImport]`, `threading.Lock`, `secrets.token_urlsafe(32)`, constants `PREVIEW_TTL_SECONDS = 600`, `MAX_STAGED_ENTRIES = 4`, `MAX_STAGED_BYTES = 100 * 1024 * 1024`. Evict expired entries first, then oldest entries until both bounds admit the new pair. Confirmation pops the entry before installation so tokens are one-time even on terminal failure.

- [ ] **Step 6: Run importer validation tests**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_local_import.py -k "preview or staging or expire"
```

Expected: all selected tests pass.

- [ ] **Step 7: Commit**

```powershell
git add economics/corpus/import_service.py economics/tests/test_local_import.py
git commit -m "feat: validate and stage economics paper imports"
```

---

### Task 3: Transactional Canonical Installation and Indexing

**Files:**
- Modify: `economics/corpus/import_service.py`
- Modify: `economics/corpus/repository.py`
- Test: `economics/tests/test_local_import.py`

**Interfaces:**
- Consumes: staged QP/MS bytes from Task 2.
- Produces: `CorpusRepository.extract_packs(paper_code: PaperCode, qp_snapshot: bytes, ms_snapshot: bytes, qp_sha256: str, ms_sha256: str) -> tuple[QuestionSourcePack, ...]`.
- Produces: `CorpusRepository.replace_paper_packs(packs: tuple[QuestionSourcePack, ...]) -> tuple[QuestionSourcePack, ...]` with one SQLite transaction.
- Produces: `ImportResult(paper_code, paper_canonical, question_numbers, qp_state, ms_state, parser_version, confidence, verification_status)`.

- [ ] **Step 1: Write failing success, reuse, conflict, and rollback tests**

```python
def test_confirm_installs_and_indexes_complete_pair(tmp_path):
    service = _service(tmp_path)
    preview = _valid_preview(service)
    result = service.confirm(preview.token)
    assert result.paper_code == "9708/42/F/M/23"
    assert result.question_numbers
    assert (service.corpus_root / "9708/2023/9708_m23_qp_42.pdf").read_bytes() == VALID_QP
    assert (service.corpus_root / "9708/2023/9708_m23_ms_42.pdf").read_bytes() == VALID_MS


def test_confirm_refuses_different_existing_asset(tmp_path):
    service = _service(tmp_path)
    target = service.corpus_root / "9708/2023"
    target.mkdir(parents=True)
    (target / "9708_m23_qp_42.pdf").write_bytes(b"%PDF-conflict")
    preview = _valid_preview(service)
    with pytest.raises(ImportFailure) as caught:
        service.confirm(preview.token)
    assert caught.value.code == "conflicting_asset"
    assert (target / "9708_m23_qp_42.pdf").read_bytes() == b"%PDF-conflict"


def test_confirm_rolls_back_new_files_when_indexing_fails(tmp_path, monkeypatch):
    service = _service(tmp_path)
    monkeypatch.setattr(service.repository, "replace_paper_packs", Mock(side_effect=RuntimeError))
    preview = _valid_preview(service)
    with pytest.raises(ImportFailure) as caught:
        service.confirm(preview.token)
    assert caught.value.code == "index_failed"
    assert not list(service.corpus_root.rglob("*.pdf"))
```

- [ ] **Step 2: Run the transaction tests and verify failure**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_local_import.py -k "confirm or rollback or conflict"
```

Expected: FAIL because installation/result interfaces are incomplete.

- [ ] **Step 3: Extract repository replacement into one SQLite transaction**

Refactor the extraction body of `index_asset()` into a public byte-snapshot
method. It validates the supplied hashes before parsing, so preview bytes are
the exact bytes later installed:

```python
def extract_packs(
    self,
    paper_code: PaperCode,
    qp_snapshot: bytes,
    ms_snapshot: bytes,
    qp_sha256: str,
    ms_sha256: str,
) -> tuple[QuestionSourcePack, ...]:
    if hashlib.sha256(qp_snapshot).hexdigest() != qp_sha256:
        raise ValueError("question paper hash mismatch")
    if hashlib.sha256(ms_snapshot).hexdigest() != ms_sha256:
        raise ValueError("mark scheme hash mismatch")
    return _extract_question_source_packs(
        paper_code=paper_code,
        qp_snapshot=qp_snapshot,
        ms_snapshot=ms_snapshot,
        qp_sha256=qp_sha256,
        ms_sha256=ms_sha256,
    )
```

Create `_extract_question_source_packs(...)` by moving the existing
`index_asset()` page parsing, question/MS intersection, max-mark, confidence,
and `QuestionSourcePack` construction into that helper without changing those
rules. Add a separate transactional replacement method:

```python
def replace_paper_packs(
    self, packs: tuple[QuestionSourcePack, ...]
) -> tuple[QuestionSourcePack, ...]:
    if not packs:
        raise ValueError("no complete QP/MS question pairs extracted; index unchanged")
    paper_canonical = packs[0].paper_code.canonical
    if any(pack.paper_code.canonical != paper_canonical for pack in packs):
        raise ValueError("source packs must belong to one paper")
    with closing(sqlite3.connect(self.db_path)) as connection:
        with connection:
            connection.execute(
                "DELETE FROM economics_question_source_packs WHERE paper_canonical = ?",
                (paper_canonical,),
            )
            connection.executemany(_INSERT, (_pack_values(pack) for pack in packs))
    return packs
```

Preserve verification status only when `_same_reviewed_evidence(existing, extracted)` is true; otherwise store `unverified`.

- [ ] **Step 4: Implement atomic file installation and rollback**

Call `extract_packs(...)` on the staged bytes before creating canonical files.
Write each new PDF to a same-directory temporary file opened with exclusive
creation, flush and `os.fsync()`, then `os.replace()` only after extraction has
returned at least one complete pack. Track only files created by this
confirmation. If `replace_paper_packs(packs)` fails, remove only those newly
created files. Reused identical files remain untouched.

Refactor existing `index_asset()` to read its secure snapshots and delegate to
`extract_packs(...)` plus `replace_paper_packs(...)`, preserving its public
behavior. Return naturally sorted question numbers from the importer result.

- [ ] **Step 5: Run full importer and repository tests**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_local_import.py economics/tests/test_source_extraction.py
```

Expected: all tests pass, excluding explicit platform capability skips.

- [ ] **Step 6: Commit**

```powershell
git add economics/corpus/import_service.py economics/corpus/repository.py economics/tests/test_local_import.py
git commit -m "feat: install and index economics paper pairs"
```

---

### Task 4: Preview and Confirmation API with Route-Aware Body Limits

**Files:**
- Modify: `economics/api/app.py`
- Modify: `economics/api/routes.py`
- Modify: `economics/api/schemas.py`
- Create: `economics/tests/test_import_api.py`

**Interfaces:**
- Produces: `POST /api/v1/economics/corpus/import-preview` multipart fields `question_paper`, `mark_scheme`.
- Produces: `POST /api/v1/economics/corpus/import-confirm` JSON `{ "previewToken": string }`.
- Produces camelCase `ImportPreviewResponse` and `ImportResultResponse`.

- [ ] **Step 1: Write failing preview and confirmation API tests**

```python
def test_import_preview_and_confirm(client):
    preview = client.post(
        "/api/v1/economics/corpus/import-preview",
        files={
            "question_paper": ("9708_m23_qp_42.pdf", VALID_QP, "application/pdf"),
            "mark_scheme": ("9708_m23_ms_42.pdf", VALID_MS, "application/pdf"),
        },
    )
    assert preview.status_code == 200
    assert preview.json()["paperCode"] == "9708/42/F/M/23"

    confirmed = client.post(
        "/api/v1/economics/corpus/import-confirm",
        json={"previewToken": preview.json()["previewToken"]},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["questionNumbers"]
```

Also assert wrong field count is 400, service `source_mismatch` maps to 400, `conflicting_asset` maps to 409, `import_expired` maps to 410, and `index_failed` maps to 500 without internal details.

- [ ] **Step 2: Write body-limit regressions**

```python
def test_preview_allows_more_than_default_128_kib(client, valid_pair_over_128k):
    response = client.post(
        "/api/v1/economics/corpus/import-preview", files=valid_pair_over_128k
    )
    assert response.status_code == 200


def test_marking_route_still_rejects_more_than_128_kib(client):
    response = client.post(
        "/api/v1/economics/marking-runs",
        content=b"x" * (128 * 1024 + 1),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
```

- [ ] **Step 3: Run API tests and verify route-not-found failures**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_import_api.py
```

Expected: FAIL with 404 for both import endpoints.

- [ ] **Step 4: Add strict schemas and service injection**

Add:

```python
class ImportConfirmRequest(StrictRequestModel):
    preview_token: str = Field(min_length=32, max_length=128)


class ImportPreviewResponse(ApiModel):
    preview_token: str
    paper_code: str
    paper_canonical: str
    qp_filename: str
    ms_filename: str
    expires_at: float


class ImportResultResponse(ApiModel):
    paper_code: str
    paper_canonical: str
    question_numbers: list[str]
    qp_state: Literal["imported", "reused"]
    ms_state: Literal["imported", "reused"]
    parser_version: str
    confidence: float = Field(ge=0, le=1)
    verification_status: Literal["unverified"]
```

Inject one lazy `CorpusImportService` through `application.state.economics_import_service` and a factory bound to the same repository.

- [ ] **Step 5: Make request-body middleware route-aware**

Add constants:

```python
DEFAULT_MAX_REQUEST_BODY_BYTES = 128 * 1024
IMPORT_PREVIEW_MAX_REQUEST_BODY_BYTES = 50 * 1024 * 1024 + 64 * 1024
IMPORT_PREVIEW_PATH = "/api/v1/economics/corpus/import-preview"
```

In middleware, select the larger limit only when `scope["method"] == "POST"` and `scope["path"] == IMPORT_PREVIEW_PATH`; retain the same streamed-byte enforcement and message-count limit.

- [ ] **Step 6: Implement endpoints and safe error mapping**

Read each `UploadFile` in bounded chunks, rejecting before exceeding 25 MiB. Convert to `UploadedPaper`, call the service, and translate only known `ImportFailure.code` values to their specified status. Always close both uploads in `finally`.

- [ ] **Step 7: Run import, request-limit, and OpenAPI tests**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests/test_import_api.py economics/tests/test_request_body_limit.py economics/tests/test_marking_api.py -k "openapi or body or import"
```

Expected: all selected tests pass; OpenAPI contains both import routes and no framework 422 response.

- [ ] **Step 8: Commit**

```powershell
git add economics/api/app.py economics/api/routes.py economics/api/schemas.py economics/tests/test_import_api.py
git commit -m "feat: expose economics paper import api"
```

---

### Task 5: Strict Frontend Import Client

**Files:**
- Modify: `economics/frontend/src/types.ts`
- Modify: `economics/frontend/src/api/client.ts`
- Modify: `economics/frontend/src/api/client.test.ts`

**Interfaces:**
- Produces: `previewPaperImport(questionPaper: File, markScheme: File): Promise<PaperImportPreview>`.
- Produces: `confirmPaperImport(previewToken: string): Promise<PaperImportResult>`.

- [ ] **Step 1: Write failing client tests**

```typescript
it('uploads the selected QP and MS as multipart data', async () => {
  fetchMock.mockResolvedValue(jsonResponse(validImportPreview))
  const qp = new File(['qp'], '9708_m23_qp_42.pdf', { type: 'application/pdf' })
  const ms = new File(['ms'], '9708_m23_ms_42.pdf', { type: 'application/pdf' })
  await previewPaperImport(qp, ms)
  const [, init] = fetchMock.mock.calls[0]
  expect(init?.body).toBeInstanceOf(FormData)
  expect((init?.body as FormData).get('question_paper')).toBe(qp)
  expect((init?.body as FormData).get('mark_scheme')).toBe(ms)
  expect((init?.headers as Record<string, string>)?.['Content-Type']).toBeUndefined()
})

it('rejects an import result with duplicate question numbers', async () => {
  fetchMock.mockResolvedValue(jsonResponse({
    ...validImportResult,
    questionNumbers: ['1(a)', '1(a)'],
  }))
  await expect(confirmPaperImport(validToken)).rejects.toMatchObject({
    code: 'invalid_response',
  })
})
```

- [ ] **Step 2: Run client tests and verify missing exports**

Run:

```powershell
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run test -- src/api/client.test.ts
```

Expected: FAIL because import types and functions do not exist.

- [ ] **Step 3: Add frontend types and strict normalisers**

```typescript
export interface PaperImportPreview {
  previewToken: string
  paperCode: string
  paperCanonical: string
  qpFilename: string
  msFilename: string
  expiresAt: number
}

export interface PaperImportResult {
  paperCode: string
  paperCanonical: string
  questionNumbers: string[]
  qpState: 'imported' | 'reused'
  msState: 'imported' | 'reused'
  parserVersion: string
  confidence: number
  verificationStatus: 'unverified'
}
```

Implement both API functions through the existing `requestJson`. Do not manually set multipart `Content-Type`; let the browser add the boundary. Validate token length, canonical identity, finite expiry, ordered unique question numbers, states, parser version, confidence, and verification status before returning.

- [ ] **Step 4: Run frontend client tests**

Run:

```powershell
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run test -- src/api/client.test.ts
```

Expected: all client tests pass.

- [ ] **Step 5: Commit**

```powershell
git add economics/frontend/src/types.ts economics/frontend/src/api/client.ts economics/frontend/src/api/client.test.ts
git commit -m "feat: add economics paper import client"
```

---

### Task 6: Teacher Import Panel and Lookup Integration

**Files:**
- Create: `economics/frontend/src/components/PaperImport.tsx`
- Create: `economics/frontend/src/components/PaperImport.test.tsx`
- Modify: `economics/frontend/src/components/PaperLookup.tsx`
- Modify: `economics/frontend/src/App.tsx`
- Modify: `economics/frontend/src/App.test.tsx`
- Modify: `economics/frontend/src/index.css`

**Interfaces:**
- `PaperImportProps.onImported(result: PaperImportResult): void`.
- `PaperLookupProps.importedPaper: { paperCode: string; questionNumber: string } | null`.
- Import success pre-fills lookup fields but does not auto-resolve or auto-grade.

- [ ] **Step 1: Write failing import-panel interaction tests**

```tsx
it('previews and confirms two selected PDFs', async () => {
  const user = userEvent.setup()
  const onImported = vi.fn()
  vi.mocked(previewPaperImport).mockResolvedValue(validPreview)
  vi.mocked(confirmPaperImport).mockResolvedValue(validResult)
  render(<PaperImport onImported={onImported} />)

  await user.upload(screen.getByLabelText('Question Paper PDF'), qpFile)
  await user.upload(screen.getByLabelText('Mark Scheme PDF'), msFile)
  await user.click(screen.getByRole('button', { name: '检查文件' }))
  expect(await screen.findByText('9708/42/F/M/23')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: '确认导入' }))
  expect(onImported).toHaveBeenCalledWith(validResult)
})

it('prevents duplicate confirmation submissions', async () => {
  vi.mocked(confirmPaperImport).mockReturnValue(new Promise(() => {}))
  // Select, preview, and click once.
  expect(screen.getByRole('button', { name: '正在导入…' })).toBeDisabled()
  expect(confirmPaperImport).toHaveBeenCalledTimes(1)
})
```

- [ ] **Step 2: Run component tests and verify missing component failure**

Run:

```powershell
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run test -- src/components/PaperImport.test.tsx
```

Expected: FAIL because `PaperImport.tsx` does not exist.

- [ ] **Step 3: Implement the import state machine**

Use explicit states `idle | previewing | ready | importing | success | error`. Require two `.pdf` files before preview. Changing either file invalidates the token and clears prior success/errors. Render backend `ApiError.message` with its safe code. Disable both action buttons during requests and use `aria-live="polite"` for status.

- [ ] **Step 4: Write failing App prefill regression**

```tsx
it('prefills imported paper and first available question without resolving', async () => {
  render(<App />)
  // Drive PaperImport mock to call onImported(validResult).
  expect(screen.getByLabelText('试卷代码')).toHaveValue('9708/42/F/M/23')
  expect(screen.getByLabelText('完整题号')).toHaveValue(validResult.questionNumbers[0])
  expect(resolvePaperQuestion).not.toHaveBeenCalled()
})
```

- [ ] **Step 5: Integrate import success with controlled lookup defaults**

Lift the lookup paper code and question number into `App`, or add a keyed `importedPaper` prop that updates local lookup state in one effect. On import success, invalidate any previously resolved source and choose the first returned question number. Keep the teacher in control: do not call `onResolve` until the existing match button is clicked.

- [ ] **Step 6: Run all frontend tests and build**

Run:

```powershell
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run test
pnpm run build
```

Expected: all Vitest files pass; TypeScript and Vite build exit 0.

- [ ] **Step 7: Commit**

```powershell
git add economics/frontend/src/components/PaperImport.tsx economics/frontend/src/components/PaperImport.test.tsx economics/frontend/src/components/PaperLookup.tsx economics/frontend/src/App.tsx economics/frontend/src/App.test.tsx economics/frontend/src/index.css
git commit -m "feat: add local paper import panel"
```

---

### Task 7: Documentation and Real `9708/42/F/M/23` Acceptance

**Files:**
- Modify: `economics/README.md`
- Verify only, do not commit: `economics/data/papers/9708/2023/9708_m23_qp_42.pdf`
- Verify only, do not commit: `economics/data/papers/9708/2023/9708_m23_ms_42.pdf`
- Verify only, do not commit: `economics/data/economics.sqlite3`

**Interfaces:**
- Consumes the completed API and frontend.
- Produces a documented local workflow and acceptance evidence.

- [ ] **Step 1: Document the local import workflow and safety behavior**

Add commands to start the Economics API/frontend, then document:

```text
1. Open http://127.0.0.1:3010.
2. Select “导入本地真题”.
3. Choose one 9708 QP and its matching MS.
4. Check the detected paper code.
5. Confirm import.
6. Select a returned question number and use the existing match action.
```

State that imported files and SQLite data remain local and untracked, differing canonical assets are never overwritten, and image-only PDFs are not supported in this release.

- [ ] **Step 2: Run the complete Economics backend suite**

Run:

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q economics/tests
```

Expected: all runnable tests pass; only environment-capability symlink tests may be explicitly skipped on Windows. No failures or errors are accepted.

- [ ] **Step 3: Run the complete frontend suite and production build**

Run:

```powershell
cd economics/frontend
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run test
pnpm run build
```

Expected: all tests pass and Vite prints a successful build.

- [ ] **Step 4: Start both local services**

Backend from repository root:

```powershell
.\.venv\Scripts\python.exe -m uvicorn economics.api.app:app --host 127.0.0.1 --port 8000
```

Frontend from `economics/frontend`:

```powershell
$env:PATH='C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin;' + $env:PATH
pnpm run dev -- --host 127.0.0.1
```

Expected: OpenAPI responds at port 8000 and the UI responds at port 3010.

- [ ] **Step 5: Perform the real browser import**

Select only:

```text
C:\U 盘\CIE经济课件\pastpapers\9708_m23_qp_42.pdf
C:\U 盘\CIE经济课件\pastpapers\9708_m23_ms_42.pdf
```

Expected preview: `9708/42/F/M/23`. Confirm import and record the returned naturally ordered question numbers. Verify the files appear only under the canonical 2023 directory and that `git status --short` does not show PDFs or generated databases.

- [ ] **Step 6: Resolve one returned question through the UI**

Use the prefilled `9708/42/F/M/23` and the first returned question number, click the existing match action, and verify exact question text plus Mark Scheme evidence appear. Confirm the API does not return `integrity_unavailable`.

- [ ] **Step 7: Run a final repository hygiene check**

Run:

```powershell
git diff --check
git status --short
```

Expected: no whitespace errors; only the intended README change is uncommitted before the final commit; no PDF, SQLite, staging, `.env`, or log file appears.

- [ ] **Step 8: Commit documentation**

```powershell
git add economics/README.md
git commit -m "docs: explain local economics paper import"
```
