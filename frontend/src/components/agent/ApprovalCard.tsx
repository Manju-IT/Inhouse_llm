import { VisualTargetPreview, getVisualProposal } from "./VisualTargetPreview";
import { AlertTriangle, Check, X } from "lucide-react";
import { useApproval, useDecideApproval } from "../../api/queries";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { notify } from "../../lib/notify";
import type { RiskLevel } from "../../api/types";

interface Props {
  approvalId: number;
  /** Optional fallback data from the event payload, used before fetch resolves. */
  fallbackToolId?: string;
  fallbackRisk?: RiskLevel;
  fallbackScope?: string;
  /** Event-derived status if the SSE stream has already reported a decision. */
  eventStatus?: string;
}

function riskTone(risk: RiskLevel): BadgeTone {
  switch (risk) {
    case "sensitive":
    case "prohibited":
      return "danger";
    case "external_write":
    case "local_destructive":
      return "warning";
    default:
      return "neutral";
  }
}

function prettyArgs(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function ApprovalCard({
  approvalId,
  fallbackToolId,
  fallbackRisk,
  fallbackScope,
  eventStatus,
}: Props) {
  const approvalQuery = useApproval(approvalId);
  const decide = useDecideApproval();

  const approval = approvalQuery.data;
  const status = eventStatus ?? approval?.status ?? "pending";
  const payload = approval?.payload ?? {};
  const toolId = (payload.tool_id as string | undefined) ?? fallbackToolId ?? "unknown tool";
  const risk = (payload.risk as RiskLevel | undefined) ?? fallbackRisk ?? "read_only";
  const scope = (payload.scope as string | undefined)
    ?? fallbackScope
    ?? approval?.scope
    ?? toolId;
  const args = payload.arguments;
  const expiresAt = approval?.expires_at;
  const visual = getVisualProposal(args);

  const decideGrant = async () => {
    try {
      await decide.mutateAsync({ approvalId, decision: "granted" });
      notify.success("Approved. The agent will continue.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to approve.");
    }
  };
  const decideDeny = async () => {
    try {
      await decide.mutateAsync({ approvalId, decision: "denied" });
      notify.info("Denied.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to deny.");
    }
  };

  const pending = status === "pending";
  const tone: BadgeTone =
    status === "granted" ? "success"
    : status === "denied" ? "danger"
    : status === "expired" ? "neutral"
    : "warning";

  return (
    <div
      className={`border rounded-lg p-3 space-y-2 ${
        pending
          ? "border-warning/40 bg-warning/5"
          : "border-border bg-surface-muted/40"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertTriangle
            size={16}
            className={pending ? "text-warning" : "text-fg-muted"}
          />
          <span className="text-sm font-semibold">
            {pending ? "Approval required" : "Approval decided"}
          </span>
          <Badge tone={tone}>{status}</Badge>
        </div>
        <Badge tone={riskTone(risk)}>{risk}</Badge>
      </div>
      <div className="text-xs text-fg-muted font-mono break-all">
        <div>{toolId}</div>
        <div className="text-[11px] mt-0.5">scope: {scope}</div>
      </div>
      {visual && <VisualTargetPreview proposal={visual}/>}
      {args ? (
        <pre className="text-xs bg-surface border border-border rounded p-2 overflow-auto max-h-40 whitespace-pre-wrap break-all">
          {prettyArgs(args)}
        </pre>
      ) : null}
      {expiresAt ? (
        <p className="text-[11px] text-fg-muted">
          Expires {new Date(expiresAt).toLocaleTimeString()}.
        </p>
      ) : null}
      {pending ? (
        <div className="flex justify-end gap-2 pt-1">
          <Button
            variant="ghost"
            size="sm"
            onClick={decideDeny}
            loading={decide.isPending && decide.variables?.decision === "denied"}
          >
            <X size={14} /> Deny
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={decideGrant}
            loading={decide.isPending && decide.variables?.decision === "granted"}
          >
            <Check size={14} /> Approve
          </Button>
        </div>
      ) : null}
    </div>
  );
}