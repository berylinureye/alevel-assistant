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
