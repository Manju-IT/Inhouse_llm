"""Convert a :class:`ToolExecutionResult` into a typed
:class:`ToolObservation` with concrete :class:`Evidence`.

Evidence is extracted from the tool's own output — never inferred or
fabricated. Each initial tool has a small extractor; unknown tools yield
no evidence, which is the honest default (the verifier will then report
``UNVERIFIED`` rather than assert success without evidence).
"""

from __future__ import annotations

from typing import Callable

from ..database.enums import EvidenceKind, ObservationStatus
from ..tools.base import Tool
from ..tools.executor import ToolExecutionResult
from .contracts import Evidence, ToolObservation


_Extractor = Callable[[dict], list[Evidence]]


def _file_evidence(output: dict, source_key: str = "path") -> list[Evidence]:
    path = output.get(source_key)
    if not isinstance(path, str) or not path:
        return []
    return [
        Evidence(
            kind=EvidenceKind.FILE,
            source=path,
            label=path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] or path,
            details={"exists": True},
        )
    ]


def _url_evidence(output: dict) -> list[Evidence]:
    url = output.get("url")
    host = output.get("host")
    if not isinstance(url, str) or not url:
        return []
    return [
        Evidence(
            kind=EvidenceKind.URL,
            source=url,
            label=host or url,
            details={"opened": bool(output.get("opened"))},
        )
    ]


def _directory_evidence(output: dict) -> list[Evidence]:
    path = output.get("path")
    if not isinstance(path, str) or not path:
        return []
    count = output.get("count")
    return [
        Evidence(
            kind=EvidenceKind.FILE,
            source=path,
            label=f"{path} ({count} entries)",
            details={"count": count, "truncated": bool(output.get("truncated"))},
        )
    ]


def _roots_evidence(output: dict) -> list[Evidence]:
    roots = output.get("roots")
    if not isinstance(roots, list):
        return []
    return [
        Evidence(kind=EvidenceKind.FILE, source=root, label=root, details={})
        for root in roots
        if isinstance(root, str) and root
    ]


def _search_evidence(output: dict) -> list[Evidence]:
    return [item for row in output.get("results", []) if isinstance(row, dict) for item in _file_evidence(row)]


def _window_evidence(output: dict) -> list[Evidence]:
    window = output.get("window") or {}
    if not output.get("verified") or not window.get("handle"):
        return []
    return [Evidence(kind=EvidenceKind.TOOL_OUTPUT, source=f"desktop:window:{window['handle']}",
        label=window.get("title") or window.get("process_name") or "Verified window",
        details={"process_id": window.get("process_id"), "activated": output.get("activated"),
                 "text_chars": len(output.get("text") or ""), "truncated": output.get("truncated", False)})]


_EXTRACTORS: dict[str, _Extractor] = {
    "desktop.switch_named_window": _window_evidence,
    "desktop.open_named_window": _window_evidence,
    "desktop.read_window_text": _window_evidence,
    "filesystem.search_files": _search_evidence,
    "filesystem.list_roots": _roots_evidence,
    "filesystem.list_directory": _directory_evidence,
    "filesystem.file_metadata": _file_evidence,
    "filesystem.open_file": _file_evidence,
    "filesystem.open_containing_folder": _file_evidence,
    "browser.open_url": _url_evidence,
}


def observe(
    *,
    tool_cls: type[Tool],
    result: ToolExecutionResult,
) -> ToolObservation:
    evidence: list[Evidence] = []
    if result.output:
        extractor = _EXTRACTORS.get(tool_cls.id)
        if extractor is not None:
            try:
                evidence = extractor(result.output)
            except Exception:  # pragma: no cover - defensive
                evidence = []

    return ToolObservation(
        status=result.status,
        data=result.output,
        error_code=result.error_code,
        error_message=result.error_message,
        duration_ms=result.duration_ms,
        evidence=evidence,
    )


def observation_summary(observation: ToolObservation) -> str:
    """Short, user-visible one-liner used in events and the final result."""
    if observation.status == ObservationStatus.SUCCEEDED:
        if observation.evidence:
            return f"succeeded with {len(observation.evidence)} evidence item(s)"
        if observation.data:
            keys = ", ".join(list(observation.data.keys())[:4])
            return f"succeeded ({keys})"
        return "succeeded"
    if observation.status == ObservationStatus.EMPTY:
        return "returned no data"
    if observation.status == ObservationStatus.PARTIAL:
        return "partially completed"
    if observation.status == ObservationStatus.UNVERIFIED:
        return "executed but could not be verified"
    if observation.status == ObservationStatus.NEEDS_APPROVAL:
        return "needs user approval"
    if observation.status == ObservationStatus.TIMEOUT:
        return f"timed out after {observation.duration_ms:.0f}ms"
    if observation.status == ObservationStatus.CANCELLED:
        return "cancelled"
    if observation.status in (
        ObservationStatus.FAILED_RECOVERABLE,
        ObservationStatus.FAILED_PERMANENT,
    ):
        code = observation.error_code or observation.status.value
        message = (observation.error_message or "").strip()
        return f"failed ({code})" + (f": {message}" if message else "")
    return observation.status.value