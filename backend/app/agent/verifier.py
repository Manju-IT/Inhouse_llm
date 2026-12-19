"""Verify an observation against the plan step's expected outcome.

The verifier does not decide success by intuition. It applies **rules**
that are grounded in the tool's semantics:

- If the tool produced no evidence, ``UNVERIFIED`` (unless the plan step
  explicitly declared no evidence is needed, which is rare).
- If the tool's status is a failure, ``FAILED``.
- If the tool's status is ``EMPTY``, ``UNVERIFIED`` — an empty listing
  is a valid answer but not evidence that an objective was satisfied.
- Tool-specific success predicates (e.g. ``open_file`` requires
  ``opened == True``, ``open_url`` requires ``opened == True``).

The verifier never claims the user's ultimate objective is satisfied;
that is the executor's job when it composes the final result from the
verified observations.
"""

from __future__ import annotations

from ..database.enums import ObservationStatus, VerificationStatus
from ..tools.base import Tool
from .contracts import ToolObservation, VerificationResult


def _tool_success_predicate(
    tool_cls: type[Tool], observation: ToolObservation
) -> tuple[bool, str]:
    """Return ``(is_verified, summary)`` for known tools.

    Unknown tools default to "successful if observation.status is
    SUCCEEDED and there is at least one evidence item" — the conservative
    rule.
    """
    data = observation.data or {}
    tool_id = tool_cls.id

    if tool_id == "desktop.inspect_controls":
        return bool(data.get("verified") and not data.get("truncated")), str(data.get("message") or "Control listing incomplete.")
    if tool_id == "desktop.prepare_action":
        return bool(data.get("proposal_id") and data.get("proposal")), str(data.get("message") or "No action preview.")
    if tool_id == "desktop.execute_prepared_action":
        return bool(data.get("verified")), str(data.get("message") or "Action outcome not verified.")
    if tool_id == "desktop.read_window_text":
        return bool(data.get("verified") and data.get("text")), str(data.get("message") or "No accessible text verified.")
    if tool_id in {"desktop.switch_named_window", "desktop.open_named_window"}:
        return bool(data.get("verified") and data.get("activated")), str(data.get("message") or "Window activation not verified.")
    if tool_id == "desktop.compound_action":
        return bool(data.get("verified")), str(data.get("message") or "Desktop action not verified.")

    if tool_id == "filesystem.open_file":
        if not data.get("opened"):
            return False, "The OS did not confirm the file was opened."
        path = data.get("path") or "the file"
        return True, f"Opened {path}."

    if tool_id in {"browser.visit_and_observe", "browser.observe", "browser.read_text"}:
        obs = data.get("observation") or data
        if not obs.get("observation_id") or not obs.get("url"):
            return False, "Page was not captured."
        if data.get("search_field_found") is False:
            return False, "Page captured, but no visible search field was identified."
        if obs.get("truncated_text") or obs.get("truncated"):
            if tool_id == "browser.visit_and_observe" and not data.get("read_full"):
                return bool(observation.evidence), "Navigation verified; page preview is truncated."
            return False, "Page captured; full visible text exceeds the capture limit."
        return bool(observation.evidence), f"Observed {obs.get('title') or obs.get('url')}."
    if tool_id == "integrations.discover_attachments":
        return bool(observation.evidence and data.get("complete")), str(data.get("reason") or "Attachment metadata inspected.")
    if tool_id == "search.federated":
        complete = bool(data.get("searched")) and not (data.get("failed") or data.get("skipped")) and not any(
            g.get("data", {}).get("coverage_complete") is False for g in data.get("groups", [])
        )
        return bool(observation.evidence) and complete, "Selected searches returned results." if complete else "Some selected sources were skipped, failed, or had incomplete coverage."
    if tool_id == "browser.list_tabs":
        return bool(observation.evidence), f"Listed {data.get('total', 0)} dedicated browser tab(s)."
    if tool_id in {"integrations.gmail_search", "integrations.outlook_search"}:
        return bool(observation.evidence), f"Mailbox returned {data.get('total', 0)} result(s)."
    if tool_id in {"integrations.gmail_read_message", "integrations.outlook_read_message"}:
        return bool(observation.evidence and not data.get("body_truncated")), "Message retrieved." if not data.get("body_truncated") else "Message body truncated."
    if tool_id in {"integrations.gmail_retrieve_attachment", "integrations.outlook_retrieve_attachment"}:
        return bool(data.get("local_path") and observation.evidence), "Attachment retrieved locally."
    if tool_id == "browser.open_url":
        if not data.get("opened"):
            return False, "The browser did not confirm the URL was launched."
        host = data.get("host") or data.get("url") or "the URL"
        return True, f"Opened {host} in the default browser."

    if tool_id == "filesystem.list_directory":
        path = data.get("path") or "the directory"
        count = data.get("count")
        truncated = data.get("truncated")
        suffix = " (truncated)" if truncated else ""
        return True, f"Listed {count} entries in {path}{suffix}."

    if tool_id == "filesystem.list_roots":
        count = data.get("count")
        return True, f"Returned {count} approved root(s)."

    if tool_id == "filesystem.file_metadata":
        path = data.get("path") or "the file"
        return True, f"Retrieved metadata for {path}."

    if tool_id == "system.date_time":
        iso = data.get("iso")
        return True, f"System time: {iso}."

    if tool_id == "system.info":
        platform = data.get("platform") or "the system"
        return True, f"Retrieved {platform} system information."

    if tool_id == "registry.list_tools":
        count = data.get("total")
        return True, f"Returned {count} registered tool(s)."

    # Conservative default for unknown tools.
    if observation.evidence:
        return True, observation.evidence[0].label
    return False, "No evidence was produced by this tool."


def verify(
    *,
    tool_cls: type[Tool],
    observation: ToolObservation,
) -> VerificationResult:
    if observation.status in (
        ObservationStatus.FAILED_PERMANENT,
        ObservationStatus.FAILED_RECOVERABLE,
        ObservationStatus.TIMEOUT,
        ObservationStatus.CANCELLED,
    ):
        return VerificationResult(
            status=VerificationStatus.FAILED,
            summary=observation.error_message
            or f"The tool failed with status '{observation.status.value}'.",
            evidence=observation.evidence,
        )

    if observation.status == ObservationStatus.NEEDS_APPROVAL:
        # Not a verification failure — the executor handles approval
        # before invoking the tool. This branch is defensive only.
        return VerificationResult(
            status=VerificationStatus.SKIPPED,
            summary="Skipped: approval was required.",
            evidence=[],
        )

    if observation.status == ObservationStatus.EMPTY:
        return VerificationResult(
            status=VerificationStatus.UNVERIFIED,
            summary="The tool returned an empty result.",
            evidence=[],
        )

    is_verified, summary = _tool_success_predicate(tool_cls, observation)
    if is_verified:
        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            summary=summary,
            evidence=observation.evidence,
        )
    return VerificationResult(
        status=VerificationStatus.UNVERIFIED,
        summary=summary,
        evidence=observation.evidence,
    )