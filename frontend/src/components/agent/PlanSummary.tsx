import { ListChecks } from "lucide-react";
import type { Plan, PlanStep } from "../../api/types";
import { Badge } from "../primitives/Badge";

interface Props {
  plan: Plan;
  isLatest?: boolean;
}

function kindLabel(step: PlanStep): string {
  if (step.kind === "tool_call") return step.tool_id ?? "tool";
  if (step.kind === "final") return "final";
  return "ask user";
}

function riskTone(risk: string | null): "neutral" | "warning" | "danger" {
  if (!risk) return "neutral";
  if (risk === "prohibited") return "danger";
  if (risk === "read_only" || risk === "local_reversible") return "neutral";
  return "warning";
}

export function PlanSummary({ plan, isLatest = true }: Props) {
  return (
    <div className="border border-border rounded-lg bg-surface-muted/40 p-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <ListChecks size={14} className="text-accent" />
          <span>Plan revision {plan.revision}</span>
          {isLatest ? <Badge tone="info">current</Badge> : null}
        </div>
        <span className="text-xs text-fg-muted">
          {plan.steps.length} step{plan.steps.length === 1 ? "" : "s"}
        </span>
      </div>
      {plan.rationale ? (
        <p className="text-sm text-fg-muted">{plan.rationale}</p>
      ) : null}
      {plan.missing_information.length > 0 ? (
        <div className="text-xs text-warning">
          <span className="font-medium">Missing: </span>
          {plan.missing_information.join("; ")}
        </div>
      ) : null}
      <ol className="space-y-1.5 mt-2">
        {plan.steps.map((step) => (
          <li key={step.step_id} className="flex items-start gap-2 text-xs">
            <span className="shrink-0 w-6 h-6 rounded-full bg-surface border border-border flex items-center justify-center font-mono">
              {step.step_index + 1}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1 flex-wrap">
                <span className="font-mono">{kindLabel(step)}</span>
                {step.risk_hint ? (
                  <Badge tone={riskTone(step.risk_hint)}>{step.risk_hint}</Badge>
                ) : null}
                {step.depends_on.length > 0 ? (
                  <span className="text-fg-muted">
                    after {step.depends_on.join(", ")}
                  </span>
                ) : null}
              </div>
              <div className="text-fg-muted mt-0.5">
                {step.description}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}