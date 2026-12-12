"""File and content fingerprints used for incremental indexing.

Two fingerprints per file:

- ``file_fingerprint`` — cheap composite of size + mtime_ns. Used to
  detect "the file was touched at all". If it matches, extraction is
  skipped entirely.
- ``extracted_text_hash`` — SHA-256 of the extracted text. Used to
  detect "the file changed on disk but produced the same text" (common
  for files that were resaved but not edited). When it matches after a
  re-extract, the chunk rows are left untouched.

Both are hex strings truncated to 32 characters; the shorter length is
sufficient collision-resistance for change detection and saves DB space.
"""

from __future__ import annotations

import hashlib
import os


def compute_file_fingerprint(size_bytes: int, mtime_ns: int) -> str:
    """Return a stable 32-char fingerprint from stat metadata."""
    material = f"{size_bytes}:{mtime_ns}".encode("ascii")
    return hashlib.sha256(material).hexdigest()[:32]


def compute_file_fingerprint_from_stat(stat_result: os.stat_result) -> str:
    return compute_file_fingerprint(
        size_bytes=int(stat_result.st_size),
        mtime_ns=int(getattr(stat_result, "st_mtime_ns", int(stat_result.st_mtime * 1e9))),
    )


def hash_text(text: str) -> str:
    """Return a 32-char hash of the given text."""
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:32]


def hash_sections(sections_texts: list[str]) -> str:
    """Hash the concatenated text of multiple sections."""
    if not sections_texts:
        return ""
    joined = "\n\n".join(sections_texts)
    return hash_text(joined)