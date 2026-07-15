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
