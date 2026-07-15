"""Offline corpus tooling for Cambridge 9708 question papers and mark schemes."""

from economics.corpus.config import PaperCandidate
from economics.corpus.manifest import PaperAsset, build_manifest

__all__ = ["PaperAsset", "PaperCandidate", "build_manifest"]
