"""Text chunker.

Takes the list of :class:`ExtractedSection` produced by a document
extractor and produces persistable chunk dicts ready for
:class:`FileChunkRepository.bulk_insert`.

Rules:

- Each section is chunked independently; ``location_label`` is preserved
  verbatim per chunk (with a ``#N`` suffix if the section is split).
- Chunk size comes from ``chunk_size_chars``; a small ``overlap`` is
  used so that a keyword near a boundary is not lost.
- ``token_estimate`` is a coarse approximation used only for sizing
  decisions and the UI; it is not a real tokenizer.
- Total chunks per file are bounded by total text length; no chunking
  happens for sections whose text is empty.
"""

from __future__ import annotations

from ..documents.types import ExtractedSection


# ~4 characters per token for English text. Deliberately coarse; the
# value is used for display and for the semantic chunker's batch sizing.
_CHARS_PER_TOKEN = 4


def _token_estimate(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // _CHARS_PER_TOKEN)


def _split_one_section(
    section: ExtractedSection,
    chunk_size: int,
    overlap: int,
) -> list[dict]:
    text = section.text
    if not text:
        return []
    label = section.location_label
    if len(text) <= chunk_size:
        return [
            {
                "chunk_index": 0,  # renumbered by the caller
                "text": text,
                "location_label": label,
                "char_start": section.char_start,
                "char_end": section.char_end,
                "token_estimate": _token_estimate(text),
            }
        ]

    step = max(1, chunk_size - overlap)
    chunks: list[dict] = []
    pos = 0
    part = 0
    while pos < len(text):
        end = min(pos + chunk_size, len(text))
        # Try to break at the last whitespace in the second half.
        if end < len(text):
            window_start = pos + chunk_size // 2
            split = text.rfind(" ", window_start, end)
            nl = text.rfind("\n", window_start, end)
            cut = max(split, nl)
            if cut > pos:
                end = cut + 1
        part_label = label
        if label:
            part_label = f"{label}#{part + 1}"
        chunks.append(
            {
                "chunk_index": 0,
                "text": text[pos:end],
                "location_label": part_label,
                "char_start": section.char_start + pos,
                "char_end": section.char_start + end,
                "token_estimate": _token_estimate(text[pos:end]),
            }
        )
        part += 1
        if end >= len(text):
            break
        pos = end - overlap if end - overlap > pos else end
    return chunks


def chunk_sections(
    sections: list[ExtractedSection],
    *,
    chunk_size_chars: int,
    overlap_chars: int,
) -> list[dict]:
    """Turn ``sections`` into a flat list of chunk dicts.

    ``chunk_index`` is monotonically incremented across sections so the
    unique constraint ``(file_id, chunk_index)`` is satisfied.
    """
    if chunk_size_chars <= 0:
        raise ValueError("chunk_size_chars must be > 0")
    overlap = max(0, min(overlap_chars, chunk_size_chars // 2))

    chunks: list[dict] = []
    next_index = 0
    for section in sections:
        part_chunks = _split_one_section(section, chunk_size_chars, overlap)
        for c in part_chunks:
            c["chunk_index"] = next_index
            next_index += 1
            chunks.append(c)
    return chunks