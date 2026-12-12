"""Extension → (FileKind, DocumentKind, language) mapping.

Pure function, no I/O. The planner sees these classifications and uses
them to select the right tool (e.g. ``documents.read`` for PDF vs
``filesystem.read_text`` for source code).

Archives are classified as ``ARCHIVE`` and document kind ``ARCHIVE`` but
are **not** extracted — only their member listing is read by the archive
inspector.
"""

from __future__ import annotations

from pathlib import Path

from ..database.enums import DocumentKind, FileKind
from .types import FileKindInfo


_DOCUMENT_EXTENSIONS: dict[str, tuple[DocumentKind, str | None]] = {
    ".pdf": (DocumentKind.PDF, None),
    ".docx": (DocumentKind.DOCX, None),
    ".xlsx": (DocumentKind.XLSX, None),
    ".pptx": (DocumentKind.PPTX, None),
    ".txt": (DocumentKind.TXT, None),
    ".md": (DocumentKind.MARKDOWN, None),
    ".markdown": (DocumentKind.MARKDOWN, None),
    ".csv": (DocumentKind.CSV, None),
    ".json": (DocumentKind.JSON, None),
    ".jsonl": (DocumentKind.JSON, None),
    ".xml": (DocumentKind.XML, None),
    ".html": (DocumentKind.HTML, None),
    ".htm": (DocumentKind.HTML, None),
}


_SOURCE_CODE_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".hh": "cpp",
    ".cs": "csharp",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".scala": "scala",
    ".lua": "lua",
    ".pl": "perl",
    ".pm": "perl",
    ".r": "r",
    ".m": "objective-c",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".ps1": "powershell",
    ".psm1": "powershell",
    ".bat": "batch",
    ".cmd": "batch",
    ".sql": "sql",
    ".graphql": "graphql",
    ".proto": "protobuf",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
    ".dockerfile": "dockerfile",
    ".tf": "terraform",
    ".tfvars": "terraform",
    ".vue": "vue",
    ".svelte": "svelte",
    ".dart": "dart",
    ".ex": "elixir",
    ".exs": "elixir",
    ".erl": "erlang",
    ".hs": "haskell",
    ".clj": "clojure",
    ".cljs": "clojure",
}


_ARCHIVE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".zip", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz",
        ".7z", ".rar", ".cab", ".iso", ".tar.gz",
    }
)


_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff",
        ".webp", ".heic", ".heif", ".svg", ".ico",
    }
)


_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma", ".opus"}
)


_VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".mpg", ".mpeg"}
)


_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".o", ".a",
        ".obj", ".lib", ".class", ".jar", ".war", ".pyc", ".pyo",
        ".pyd", ".whl", ".apk", ".ipa", ".deb", ".rpm", ".msi",
        ".appx", ".msix", ".lnk", ".sys", ".com", ".scr",
    }
)


def _normalize_extension(ext: str) -> str:
    """Return the lowercase extension with a leading dot (or empty string)."""
    if not ext:
        return ""
    e = ext.strip().lower()
    if not e.startswith("."):
        e = "." + e
    return e


def _compound_extension(name: str) -> str:
    """Detect compound extensions like ``.tar.gz``."""
    lowered = name.lower()
    for compound in (".tar.gz", ".tar.bz2", ".tar.xz"):
        if lowered.endswith(compound):
            return compound
    return ""


def detect_from_path(path: Path | str) -> FileKindInfo:
    """Classify a path by extension."""
    p = Path(path) if isinstance(path, str) else path
    name = p.name
    compound = _compound_extension(name)
    ext = _normalize_extension(compound or p.suffix)

    if compound:
        return FileKindInfo(
            file_kind=FileKind.ARCHIVE.value,
            document_kind=DocumentKind.ARCHIVE.value,
            extension=ext,
            language=None,
        )

    if ext in _DOCUMENT_EXTENSIONS:
        kind, language = _DOCUMENT_EXTENSIONS[ext]
        return FileKindInfo(
            file_kind=FileKind.DOCUMENT.value,
            document_kind=kind.value,
            extension=ext,
            language=language,
        )
    if ext in _SOURCE_CODE_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.SOURCE_CODE.value,
            document_kind=DocumentKind.SOURCE_CODE.value,
            extension=ext,
            language=_SOURCE_CODE_EXTENSIONS[ext],
        )
    if ext in _ARCHIVE_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.ARCHIVE.value,
            document_kind=DocumentKind.ARCHIVE.value,
            extension=ext,
            language=None,
        )
    if ext in _IMAGE_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.IMAGE.value,
            document_kind=DocumentKind.UNKNOWN.value,
            extension=ext,
            language=None,
        )
    if ext in _AUDIO_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.AUDIO.value,
            document_kind=DocumentKind.UNKNOWN.value,
            extension=ext,
            language=None,
        )
    if ext in _VIDEO_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.VIDEO.value,
            document_kind=DocumentKind.UNKNOWN.value,
            extension=ext,
            language=None,
        )
    if ext in _BINARY_EXTENSIONS:
        return FileKindInfo(
            file_kind=FileKind.BINARY.value,
            document_kind=DocumentKind.UNKNOWN.value,
            extension=ext,
            language=None,
        )

    return FileKindInfo(
        file_kind=FileKind.OTHER.value,
        document_kind=DocumentKind.UNKNOWN.value,
        extension=ext,
        language=None,
    )


def is_indexable(file_kind: str) -> bool:
    """Return ``True`` if content extraction is meaningful for this kind.

    Images, audio, video, binaries, and archives are NOT text-extracted
    in Phase 4. They may appear in filename search results; they do not
    appear in content search results.
    """
    return file_kind in {
        FileKind.DOCUMENT.value,
        FileKind.SOURCE_CODE.value,
    }