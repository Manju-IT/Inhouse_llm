import { useMemo } from "react";
import {
  AlertCircle, CheckCircle2, Clock, Flag, Hammer, ListChecks,
  RefreshCw, ShieldAlert, XCircle,
} from "lucide-react";
import type {
  Evidence, FinalStatus, ObservationStatus, TaskEvent, TaskEventKind,
} from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { ApprovalCard } from "./ApprovalCard";

// --------------------------------------------------------------------
// Timeline item shapes
// --------------------------------------------------------------------

interface PlanItem {
  type: "plan";
  id: string;
  seq: number;
  revision: number;
  step_count: number;
  rationale: string;
  isRevision: boolean;
}

interface StepItem {
  type: "step";
  id: string;
  seq: number;
  step_id: string;
  step_index: number;
  tool_id: string | null;
  description: string;
  kind: string;
  status: "running" | "executing" | "succeeded" | "failed";
  observation?: {
    status: ObservationStatus;
    summary: string;
    duration_ms: number;
    evidence_count: number;
  };
  verification?: string;
  verification_summary?: string;
  error?: string;
}

interface ApprovalItem {
  type: "approval";
  id: string;
  seq: number;
  approval_id: number;
  step_id?: string;
  tool_id?: string;
  risk?: string;
  scope?: string;
  eventStatus: string;
}

interface ReplanItem {
  type: "replan";
  id: string;
  seq: number;
  reason: string;
}

interface FinalItem {
  type: "final";
  id: string;
  seq: number;
  status: FinalStatus;
  summary: string;
  evidence_count?: number;
}

type TimelineItem = PlanItem | StepItem | ApprovalItem | ReplanItem | FinalItem;

// --------------------------------------------------------------------
// Event → timeline reducer
// --------------------------------------------------------------------

function isTerminal(kind: TaskEventKind): boolean {
  return (
    kind === "task.completed" ||
    kind === "task.failed" ||
    kind === "task.cancelled" ||
    kind === "task.partially_completed"
  );
}

function deriveFinalStatus(kind: TaskEventKind, payloadStatus: string | undefined): FinalStatus {
  if (payloadStatus === "needs_user_input") return "needs_user_input";
  if (payloadStatus === "partially_completed") return "partially_completed";
  if (kind === "task.cancelled") return "cancelled";
  if (kind === "task.failed") return "failed";
  return "completed";
}

function buildTimeline(events: TaskEvent[]): TimelineItem[] {
  const stepMap = new Map<string, { item: StepItem; firstSeq: number }>();
  const approvalMap = new Map<number, { item: ApprovalItem; firstSeq: number }>();
  const ordered: { item: TimelineItem; firstSeq: number }[] = [];

  for (const event of events) {
    const p = event.payload;
    switch (event.kind) {
      case "plan.created":
      case "plan.revised": {
        ordered.push({
          firstSeq: event.seq,
          item: {
            type: "plan",
            id: `plan-${event.seq}`,
            seq: event.seq,
            revision: Number(p.revision ?? 0),
            step_count: Number(p.step_count ?? 0),
            rationale: String(p.rationale ?? ""),
            isRevision: event.kind === "plan.revised",
          },
        });
        break;
      }
      case "step.started": {
        const stepId = String(p.step_id ?? "");
        if (!stepId) break;
        const item: StepItem = {
          type: "step",
          id: `step-${stepId}`,
          seq: event.seq,
          step_id: stepId,
          step_index: Number(p.step_index ?? 0),
          tool_id: (p.tool_id as string | null) ?? null,
          description: String(p.description ?? ""),
          kind: String(p.kind ?? "tool_call"),
          status: "running",
        };
        const existing = stepMap.get(stepId);
        if (existing) existing.item = item;
        else stepMap.set(stepId, { item, firstSeq: event.seq });
        break;
      }
      case "tool.executing": {
        const entry = stepMap.get(String(p.step_id ?? ""));
        if (entry) entry.item = { ...entry.item, status: "executing" };
        break;
      }
      case "observation.received": {
        const entry = stepMap.get(String(p.step_id ?? ""));
        if (!entry) break;
        entry.item = {
          ...entry.item,
          observation: {
            status: String(p.status ?? "succeeded") as ObservationStatus,
            summary: String(p.summary ?? ""),
            duration_ms: Number(p.duration_ms ?? 0),
            evidence_count: Number(p.evidence_count ?? 0),
          },
        };
        break;
      }
      case "step.completed": {
        const entry = stepMap.get(String(p.step_id ?? ""));
        if (!entry) break;
        entry.item = {
          ...entry.item,
          status: "succeeded",
          verification: p.verification ? String(p.verification) : undefined,
          verification_summary: p.summary ? String(p.summary) : undefined,
        };
        break;
      }
      case "step.failed": {
        const entry = stepMap.get(String(p.step_id ?? ""));
        if (!entry) break;
        entry.item = {
          ...entry.item,
          status: "failed",
          error: p.error_message
            ? `${p.error_code ?? "error"}: ${p.error_message}`
            : "step failed",
        };
        break;
      }
      case "verification.failed": {
        const entry = stepMap.get(String(p.step_id ?? ""));
        if (!entry) break;
        entry.item = {
          ...entry.item,
          verification: "failed",
          verification_summary: String(p.summary ?? ""),
        };
        break;
      }
      case "approval.requested": {
        const approvalId = Number(p.approval_id ?? 0);
        if (!approvalId) break;
        approvalMap.set(approvalId, {
          firstSeq: event.seq,
          item: {
            type: "approval",
            id: `approval-${approvalId}`,
            seq: event.seq,
            approval_id: approvalId,
            step_id: p.step_id ? String(p.step_id) : undefined,
            tool_id: p.tool_id ? String(p.tool_id) : undefined,
            risk: p.risk ? String(p.risk) : undefined,
            scope: p.scope ? String(p.scope) : undefined,
            eventStatus: "pending",
          },
        });
        break;
      }
      case "approval.decided": {
        const approvalId = Number(p.approval_id ?? 0);
        const entry = approvalMap.get(approvalId);
        if (entry) {
          entry.item = {
            ...entry.item,
            eventStatus: String(p.status ?? entry.item.eventStatus),
          };
        }
        break;
      }
      case "replanning": {
        ordered.push({
          firstSeq: event.seq,
          item: {
            type: "replan",
            id: `replan-${event.seq}`,
            seq: event.seq,
            reason: String(p.reason ?? ""),
          },
        });
        break;
      }
      default:
        if (isTerminal(event.kind)) {
          ordered.push({
            firstSeq: event.seq,
            item: {
              type: "final",
              id: `final-${event.seq}`,
              seq: event.seq,
              status: deriveFinalStatus(
                event.kind,
                p.status ? String(p.status) : undefined,
              ),
              summary: String(p.summary ?? ""),
              evidence_count: p.evidence_count !== undefined
                ? Number(p.evidence_count) : undefined,
            },
          });
        }
        break;
    }
  }

  const all: { item: TimelineItem; firstSeq: number }[] = [
    ...ordered,
    ...Array.from(stepMap.values()),
    ...Array.from(approvalMap.values()),
  ];
  all.sort((a, b) => a.firstSeq - b.firstSeq);
  return all.map((e) => e.item);
}

// --------------------------------------------------------------------
// Styling helpers
// --------------------------------------------------------------------

function observationTone(status: ObservationStatus): BadgeTone {
  switch (status) {
    case "succeeded": return "success";
    case "empty": return "neutral";
    case "partial": return "warning";
    case "unverified": return "warning";
    case "needs_approval": return "warning";
    case "cancelled": return "neutral";
    case "timeout": return "danger";
    case "failed_recoverable":
    case "failed_permanent":
      return "danger";
    default:
      return "neutral";
  }
}

function finalTone(status: FinalStatus): BadgeTone {
  switch (status) {
    case "completed": return "success";
    case "partially_completed": return "warning";
    case "needs_user_input": return "warning";
    case "cancelled": return "neutral";
    case "failed": return "danger";
    default:
      return "neutral";
  }
}

function finalIcon(status: FinalStatus) {
  if (status === "completed") return <CheckCircle2 size={16} className="text-success" />;
  if (status === "failed") return <XCircle size={16} className="text-danger" />;
  if (status === "partially_completed" || status === "needs_user_input")
    return <AlertCircle size={16} className="text-warning" />;
  return <Clock size={16} className="text-fg-muted" />;
}

// --------------------------------------------------------------------
// Render
// --------------------------------------------------------------------

interface Props {
  events: TaskEvent[];
  emptyHint?: string;
}

export function ExecutionTimeline({ events, emptyHint }: Props) {
  const items = useMemo(() => buildTimeline(events), [events]);

  if (items.length === 0) {
    return (
      <div className="text-sm text-fg-muted text-center py-8">
        {emptyHint ?? "Waiting for the agent to start…"}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {items.map((item) => {
        if (item.type === "plan") {
          return (
            <div
              key={item.id}
              className="border border-border rounded-lg bg-surface-muted/40 p-3"
            >
              <div className="flex items-center gap-2 text-sm font-semibold">
                <ListChecks size={14} className="text-accent" />
                <span>
                  {item.isRevision ? "Replanned" : "Plan"} (revision {item.revision})
                </span>
                <Badge tone="info">{item.step_count} steps</Badge>
              </div>
              {item.rationale ? (
                <p className="text-sm text-fg-muted mt-1">{item.rationale}</p>
              ) : null}
            </div>
          );
        }
        if (item.type === "replan") {
          return (
            <div
              key={item.id}
              className="flex items-center gap-2 text-xs text-warning border-l-2 border-warning pl-3 py-1"
            >
              <RefreshCw size={12} />
              <span>Replanning: {item.reason || "the previous plan could not continue."}</span>
            </div>
          );
        }
        if (item.type === "step") {
          return (
            <div
              key={item.id}
              className="border border-border rounded-lg bg-surface p-3 space-y-1.5"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="shrink-0 w-6 h-6 rounded-full bg-surface-muted border border-border flex items-center justify-center text-xs font-mono">
                    {item.step_index + 1}
                  </span>
                  <Hammer size={12} className="text-fg-muted shrink-0" />
                  <span className="font-mono text-xs truncate">
                    {item.tool_id ?? item.kind}
                  </span>
                </div>
                <StepStatusBadge status={item.status} />
              </div>
              {item.description ? (
                <p className="text-sm text-fg-muted">{item.description}</p>
              ) : null}
              {item.observation ? (
                <div className="flex items-center gap-2 text-xs">
                  <Badge tone={observationTone(item.observation.status)}>
                    {item.observation.status}
                  </Badge>
                  <span className="text-fg-muted truncate">
                    {item.observation.summary}
                  </span>
                  <span className="text-fg-muted ml-auto shrink-0">
                    {Math.round(item.observation.duration_ms)}ms
                  </span>
                </div>
              ) : null}
              {item.verification && item.verification !== "verified" ? (
                <div className="text-xs text-warning">
                  verification: {item.verification}
                  {item.verification_summary ? ` — ${item.verification_summary}` : ""}
                </div>
              ) : null}
              {item.error ? (
                <div className="text-xs text-danger">{item.error}</div>
              ) : null}
            </div>
          );
        }
        if (item.type === "approval") {
          return (
            <ApprovalCard
              key={item.id}
              approvalId={item.approval_id}
              fallbackToolId={item.tool_id}
              fallbackRisk={item.risk as never}
              fallbackScope={item.scope}
              eventStatus={item.eventStatus}
            />
          );
        }
        // final
        return (
          <div
            key={item.id}
            className={`border rounded-lg p-3 ${
              item.status === "failed"
                ? "border-danger/40 bg-danger/5"
                : item.status === "cancelled"
                  ? "border-border bg-surface-muted/40"
                  : "border-success/40 bg-success/5"
            }`}
          >
            <div className="flex items-center gap-2 mb-1">
              {finalIcon(item.status)}
              <span className="text-sm font-semibold capitalize">
                {item.status.replace(/_/g, " ")}
              </span>
              {item.evidence_count !== undefined ? (
                <Badge tone={finalTone(item.status)}>
                  {item.evidence_count} evidence
                </Badge>
              ) : null}
            </div>
            <p className="text-sm text-fg-muted">{item.summary || "—"}</p>
          </div>
        );
      })}
    </div>
  );
}

function StepStatusBadge({ status }: { status: StepItem["status"] }) {
  const map: Record<StepItem["status"], { tone: BadgeTone; label: string }> = {
    running: { tone: "info", label: "running" },
    executing: { tone: "info", label: "executing" },
    succeeded: { tone: "success", label: "succeeded" },
    failed: { tone: "danger", label: "failed" },
  };
  const { tone, label } = map[status];
  return <Badge tone={tone}>{label}</Badge>;
}

// Re-exported for use in TaskDetailView.
export { ShieldAlert, Flag };

// Utility to render evidence chips (used by callers that have full Evidence[]).
export function EvidenceChips({ evidence }: { evidence: Evidence[] }) {
  if (evidence.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1 mt-1">
      {evidence.map((e, i) => (
        <span
          key={`${e.kind}:${e.source}:${i}`}
          className="inline-flex items-center gap-1 px-1.5 py-0.5 text-[11px] rounded border border-border bg-surface-muted/60"
          title={e.source}
        >
          <span className="text-fg-muted">{e.kind}</span>
          <span className="font-mono truncate max-w-[200px]">{e.label}</span>
        </span>
      ))}
    </div>
  );
}