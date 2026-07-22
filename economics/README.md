# Cambridge 9708 Economics Assistant

This directory contains the isolated Cambridge International AS & A Level
Economics (9708) assistant. Its domain models, corpus, grading code, API,
frontend, persistence, and tests remain separate from the Mathematics product.

Run the identifier tests from the repository root:

```bash
PYTHONPATH=. pytest -q economics/tests/test_paper_codes.py
```

Raw question papers and mark schemes belong under `data/papers/` and are not
tracked by Git.

## Sample-only validation hold

The broad historical crawl is intentionally paused. Until the teacher approves
the extraction and grading quality, keep only the existing
`9708_s24_qp_22.pdf` / `9708_s24_ms_22.pdf` pair and do not run the corpus
downloader for additional candidates.

Generate a read-only, machine-readable audit of the files and source index:

```bash
PYTHONPATH=. python -m economics.corpus.audit
```

The audit never sends network requests or creates a missing database. The
current sample should report one complete QP/MS pair, eight complete source
packs, no missing assets, no checksum conflicts, and all eight packs as
`unverified` until a teacher reviews their extracted text.

## Marking safety boundaries

- A marking request must echo the resolver's exact source snapshot and
  fingerprint. If the indexed text, PDF hashes, pages, parser, confidence, or
  verification status changes, the API rejects grading and requires a fresh
  preview.
- Marking runs persist only the essay SHA-256 and counts, never the complete
  essay. Teacher-review submissions resend the same essay only for transient
  identity and reconstruction checks; the essay is not added to SQLite.
- The API enforces its 128 KiB body limit against bytes actually received,
  including requests without `Content-Length`.

## Local verification

```bash
PYTHONPATH=. pytest -q economics/tests
cd economics/frontend && npm test && npm run build
```

The frontend development server binds to `127.0.0.1` by default. Set
`ECONOMICS_DEV_HOST` explicitly only when LAN access is intended.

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
