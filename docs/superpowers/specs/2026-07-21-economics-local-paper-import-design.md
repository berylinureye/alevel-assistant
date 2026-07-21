# Economics Local Paper Import Design

## Goal

Add a teacher-facing local import flow to the standalone Cambridge 9708
Economics workspace. The first release imports one exact Question Paper and
Mark Scheme pair selected in the browser, validates the pair, copies it into
the canonical corpus, indexes complete question/source blocks, and makes the
paper immediately resolvable on Windows.

The acceptance fixture is:

- `9708_m23_qp_42.pdf`
- `9708_m23_ms_42.pdf`
- Cambridge display code `9708/42/F/M/23`

Bulk folder import, automatic historical crawling, non-9708 subjects, and OCR
for image-only papers are outside this release.

## User Experience

The existing "先锁定真题与评分标准" area gains an "导入本地真题" action.
It opens an import panel with two explicit file inputs:

1. Question Paper PDF
2. Mark Scheme PDF

After both files are selected, the teacher requests a preview. The preview
shows the canonical paper code, detected filenames, pair status, and any
blocking validation errors. No corpus file or index row is created during
preview.

When the preview is valid, the teacher selects "确认导入". A successful import
shows the canonical paper code and naturally ordered question numbers that can
now be entered in the existing resolver form.

## Architecture

### Import preview

`POST /api/v1/economics/corpus/import-preview` accepts exactly two multipart
PDF files. The backend:

- enforces per-file and total request size limits;
- validates the `%PDF-` signature and that PyMuPDF can open each document;
- recognises canonical 9708 QP/MS identities, allowing harmless duplicate
  download suffixes such as ` (1)` and surrounding whitespace;
- rejects filenames that cannot be mapped unambiguously;
- checks that subject, session, year, paper, and variant match;
- checks that one file is a QP and the other is its MS;
- computes SHA-256 digests;
- stores the validated bytes in a bounded, short-lived server-side staging
  entry; and
- returns a one-time preview token and the canonical display code.

The preview token is opaque, expires after a short fixed interval, and is
bound to the two hashes and detected paper identity. Raw local paths are never
sent by the browser and are not persisted.

For this local release, each PDF is limited to 25 MiB and the complete
multipart request is limited to 50 MiB plus 64 KiB of multipart overhead.
Preview entries expire after 10 minutes. The process stores at most four
entries and at most 100 MiB of staged bytes; the oldest entry is evicted before
accepting a new entry that would exceed either bound.

### Import confirmation

`POST /api/v1/economics/corpus/import-confirm` accepts the preview token. The
backend revalidates the staged identity and hashes, then targets:

```text
economics/data/papers/9708/<year>/
```

with exact canonical filenames. It follows these conflict rules:

- absent destination: prepare the new canonical file;
- existing destination with the same SHA-256: reuse it;
- existing destination with different content: return `conflicting_asset`
  without overwriting anything.

The importer extracts QP and MS page text before committing corpus changes.
It must find at least one question number present in both documents. It then
commits the canonical pair and corresponding SQLite source packs as one
logical operation. If indexing fails, newly created files are removed and the
prior database state remains unchanged. Pre-existing identical files are
never removed during rollback.

Successful confirmation consumes the preview token and returns the paper code,
canonical identifier, imported/reused file state, parser version, extraction
confidence, verification status, and available question numbers.

## Component Boundaries

### Corpus import service

A focused Economics corpus import module owns filename normalisation, pair
validation, staging, conflict checks, transactional installation, and rollback.
It calls the existing manifest/extraction/repository logic through explicit
interfaces rather than duplicating extraction rules in API routes.

### Corpus repository

The repository retains ownership of source-pack extraction and SQLite writes.
It gains a platform-compatible secure snapshot reader. Unix continues to use
directory file descriptors and `O_NOFOLLOW`. Windows uses resolved-path
containment checks plus regular-file/reparse-point validation, bounded binary
reads, PDF signature validation, and SHA-256 verification.

The Windows implementation must reject symlinks, junctions, reparse points,
directories, devices, and paths escaping the configured corpus root. It must
not weaken the existing Unix path.

### API

Routes remain isolated under `/api/v1/economics`. Multipart parsing, error
translation, and response schemas live in the Economics API package. Preview
staging is process-local for this first local-only release and is bounded by
entry count, byte count, and expiry.

The request-body middleware applies the larger bounded multipart allowance
only to `POST /api/v1/economics/corpus/import-preview`. All existing endpoints,
including essay marking and teacher review, retain the current 128 KiB limit.
`import-confirm` contains only an opaque token and also retains the 128 KiB
limit.

### Frontend

The import UI is a focused component used by the existing paper lookup area.
It owns file selection and progress state; API payload validation remains in
the frontend API client. A successful import pre-fills the paper code and
offers an available question number without silently initiating grading.

## Security and Privacy

- Only two explicitly selected files are uploaded.
- No arbitrary client filesystem path is accepted.
- Only Cambridge 9708 Papers 1-4, variants 1-3, and supported sessions are
  accepted.
- Duplicate suffix normalisation must yield one unambiguous canonical name.
- Upload, staging, and PDF size limits are enforced against bytes received.
- Staging entries expire and are removed after success or terminal failure.
- Existing different-content assets are never overwritten.
- Imported source packs start as `unverified`; teacher confirmation of source
  extraction remains separate from file import.
- Essay text and grading persistence behavior are unchanged.

## Errors

The API returns the existing structured error envelope with these import codes:

- `invalid_pdf`: invalid signature, unreadable PDF, or invalid document type;
- `filename_unrecognised`: filename cannot be mapped unambiguously;
- `source_mismatch`: QP and MS identities differ;
- `unsupported_paper`: not a supported 9708 Paper 1-4/variant 1-3 asset;
- `conflicting_asset`: canonical destination contains different bytes;
- `no_complete_questions`: extraction finds no complete QP/MS intersection;
- `import_expired`: staging token is unknown, expired, or consumed;
- `index_failed`: installation or indexing failed and was rolled back.

Errors never expose server paths, hashes not already known to the client, PDF
content, or stack traces.

## Testing

Backend tests cover:

- canonical filenames and duplicate suffix normalisation;
- reversed QP/MS upload order;
- invalid PDFs and filename ambiguity;
- mismatched year/session/paper/variant;
- size and staging limits;
- preview expiry and one-time token use;
- identical-file reuse and different-file conflict;
- extraction success and empty-intersection rejection;
- rollback after file or database failure;
- Windows containment, regular-file, and reparse-point rejection;
- existing Unix no-follow behavior; and
- successful resolve after import without `integrity_unavailable`.

Frontend tests cover file selection, preview states, errors, confirmation,
successful form prefill, and prevention of duplicate submissions. The existing
frontend test suite and production build remain required.

## Acceptance Criteria

1. Selecting the local `9708_m23_qp_42.pdf` and `9708_m23_ms_42.pdf` produces
   a preview for `9708/42/F/M/23`.
2. Confirmation installs or safely reuses the canonical files and indexes at
   least one complete question.
3. The UI displays available question numbers after import.
4. Resolving the imported paper and a returned question number displays exact
   question and Mark Scheme evidence.
5. Windows resolution does not return `integrity_unavailable` for safe local
   canonical files.
6. Conflicting destination files are not overwritten.
7. Failed imports leave neither half-installed file pairs nor partial new
   index rows.
8. Backend import tests, frontend tests, and the production frontend build
   pass.
