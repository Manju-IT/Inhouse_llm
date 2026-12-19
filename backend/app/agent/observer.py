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
                 "text_chars": len(output.get("text") or ""), "truncated": output.get("truncated", False),
                 "text_source": output.get("source"), "visual_snapshot_id": output.get("visual_snapshot_id"),
                 "captured_at": output.get("captured_at"), "average_confidence": output.get("average_confidence")})]


def _semantic_evidence(output: dict) -> list[Evidence]:
    if not output.get("issued") or not output.get("proposal_id"):
        return []
    return [Evidence(kind=EvidenceKind.TOOL_OUTPUT, source="desktop:action:" + output["proposal_id"],
        label=str(output.get("message") or "Semantic action returned"),
        details={"target": output.get("target"), "method": output.get("method"), "verified": output.get("verified", False), "screen_change": output.get("screen_change"), "change_fraction": output.get("change_fraction")})]


_EXTRACTORS: dict[str, _Extractor] = {
    "desktop.execute_prepared_action": _semantic_evidence,
    "desktop.switch_named_window": _window_evidence,
    "desktop.open_named_window": _window_evidence,
    "desktop.read_window_text": _window_evidence,
    "desktop.inspect_controls": _window_evidence,
    "filesystem.search_files": _search_evidence,
    "filesystem.list_roots": _roots_evidence,
    "filesystem.list_directory": _directory_evidence,
    "filesystem.file_metadata": _file_evidence,
    "filesystem.open_file": _file_evidence,
    "filesystem.open_containing_folder": _file_evidence,
    "browser.open_url": _url_evidence,
}


def _browser_evidence(output: dict) -> list[Evidence]:
    obs = output.get("observation") or output
    if obs.get("observation_id") and obs.get("url"):
        return [Evidence(kind=EvidenceKind.URL, source=str(obs["url"])[:2000],
            label=str(obs.get("title") or obs["url"])[:500], details={
                "observation_id": obs["observation_id"], "tab_id": obs.get("tab_id"),
                "visible_text_chars": len(obs.get("visible_text") or ""),
                "truncated": bool(obs.get("truncated_text") or obs.get("truncated")),
                "search_field_count": len(output.get("search_fields") or [])})]
    return []


def _tabs_evidence(output: dict) -> list[Evidence]:
    tabs = output.get("items")
    if not isinstance(tabs, list) or output.get("total") != len(tabs):
        return []
    return [Evidence(kind=EvidenceKind.TOOL_OUTPUT, source="browser:tabs",
        label=f"Listed {len(tabs)} dedicated browser tab(s)",
        details={"total": len(tabs), "session_id": output.get("session_id")})] + [
        Evidence(kind=EvidenceKind.TOOL_OUTPUT, source="browser:tab:" + str(t["tab_id"]),
                 label=str(t.get("title") or t.get("url") or "Untitled tab")[:500],
                 details={"url": t.get("url"), "active": t.get("is_active")})
        for t in tabs if isinstance(t, dict) and t.get("tab_id")]


def _email_evidence(output: dict) -> list[Evidence]:
    if isinstance(output.get("hits"), list):
        hits = output["hits"]
        return [Evidence(kind=EvidenceKind.TOOL_OUTPUT, source="email:search",
                    label=f"Mailbox search returned {len(hits)} result(s)",
                    details={"total": len(hits), "account_id": output.get("account_id")})] + [
            Evidence(kind=EvidenceKind.EMAIL, source=str(h["item_id"])[:2000],
                     label=str(h.get("title") or "(no subject)")[:500],
                     details={"account_id": output.get("account_id"), "url": h.get("url"),
                              "sender": h.get("sender"), "retrieval_status": h.get("retrieval_status")})
            for h in hits if isinstance(h, dict) and h.get("item_id")]
    if output.get("item_id") and output.get("local_path"):
        return _file_evidence(output, "local_path")
    if output.get("item_id") and ("body_text" in output or "attachments" in output or output.get("url")):
        return [Evidence(kind=EvidenceKind.EMAIL, source=str(output["item_id"])[:2000],
                 label=str(output.get("title") or "Mailbox item")[:500],
                 details={"account_id": output.get("account_id"), "attachment_count": len(output.get("attachments") or []),
                          "url": output.get("url")})]
    return []

def _federated_evidence(output: dict) -> list[Evidence]:
    found = []
    for group in output.get("groups", []):
        if group.get("status") != "searched":
            continue
        child = group.get("data") or {}
        if group.get("account_id") is not None:
            found.extend(_email_evidence(child))
        else:
            for item in child.get("results", []):
                found.extend(_file_evidence(item))
            found.append(Evidence(kind=EvidenceKind.TOOL_OUTPUT,source=group["source"],label=f"Returned {len(child.get('results', []))} file result(s)."))
    return found

_EXTRACTORS.update({
    "integrations.discover_attachments": lambda d: [Evidence(kind=EvidenceKind.TOOL_OUTPUT,
        source="mail:attachment_discovery",label=f"Inspected {d.get('inspected',0)} email(s); {len(d.get('candidates',[]))} attachment candidate(s).")],
    "search.federated": _federated_evidence,
    "browser.list_tabs": _tabs_evidence,
    "browser.observe": _browser_evidence,
    "browser.read_text": _browser_evidence,
    "browser.visit_and_observe": _browser_evidence,
    **{f"integrations.{provider}_{op}": _email_evidence
       for provider in ("gmail", "outlook")
       for op in ("search", "read_message", "list_attachments", "retrieve_attachment")},
    "integrations.open_original": _email_evidence,
})

def observe(
    *,
    tool_cls: type[Tool],
    result: ToolExecutionResult,
) -> ToolObservation:
    evidence: list[Evidence] = []
    if result.output:
        extractor = _EXTRACTORS.get(tool_cls.id)
        if extractor is None and tool_cls.category == "browser":
            extractor = _browser_evidence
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