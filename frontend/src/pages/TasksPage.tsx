import { useState } from "react";
import { Activity, Plus } from "lucide-react";
import {
  useCancelTask, useCreateTask, useTask, useTaskPlans,
  useTaskSteps, useTasks,
} from "../api/queries";
import { ExecutionTimeline, EvidenceChips } from "../components/agent/ExecutionTimeline";
import { PlanSummary } from "../components/agent/PlanSummary";
import { Badge, type BadgeTone } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { Dialog } from "../components/primitives/Dialog";
import { EmptyState } from "../components/primitives/EmptyState";
import { Input } from "../components/primitives/Input";
import { Spinner } from "../components/primitives/Spinner";
import { useTaskEventStream } from "../hooks/useTaskEventStream";
import { notify } from "../lib/notify";
import type { ExecutionStepDetail, Task, TaskStatus } from "../api/types";

const TERMINAL: TaskStatus[] = [
  "completed", "partially_completed", "failed", "cancelled", "interrupted",
];

function statusTone(status: TaskStatus): BadgeTone {
  switch (status) {
    case "completed": return "success";
    case "failed":
    case "interrupted": return "danger";
    case "cancelled": return "neutral";
    case "running":
    case "queued": return "info";
    case "waiting_for_approval": return "warning";
    default: return "neutral";
  }
}

type DetailTab = "timeline" | "plan" | "steps" | "result";

function TaskDetailDialog({
  publicId, onClose,
}: { publicId: string; onClose: () => void }) {
  const taskQuery = useTask(publicId);
  const plansQuery = useTaskPlans(publicId);
  const stepsQuery = useTaskSteps(publicId);
  const { events, error } = useTaskEventStream(publicId);
  const [tab, setTab] = useState<DetailTab>("timeline");

  const task = taskQuery.data;
  const plans = plansQuery.data?.items ?? [];
  const latestPlan = plans.length > 0 ? plans[plans.length - 1] : null;
  const steps = stepsQuery.data?.items ?? [];

  const agentResult = (task?.extra?.agent_result ?? null) as
    | {
        status: string;
        summary: string;
        evidence: Array<{ kind: string; label: string; source: string; details: Record<string, unknown> }>;
        steps_executed: number;
        tool_calls: number;
      }
    | null;

  return (
    <Dialog open onClose={onClose} title={task?.instruction ?? "Task"}>
      <div className="max-h-[70vh] flex flex-col gap-3">
        <div className="flex items-center gap-2 flex-wrap text-xs">
          {task ? <Badge tone={statusTone(task.status)}>{task.status}</Badge> : null}
          <span className="text-fg-muted font-mono">{publicId}</span>
        </div>
        <div className="flex gap-1 border-b border-border text-xs">
          {(["timeline", "plan", "steps", "result"] as DetailTab[]).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-3 py-1.5 border-b-2 ${
                tab === t
                  ? "border-accent text-accent"
                  : "border-transparent text-fg-muted hover:text-fg"
              }`}
            >
              {t}
            </button>
          ))}
        </div>
        <div className="overflow-auto">
          {tab === "timeline" ? (
            error ? (
              <p className="text-sm text-danger">
                Stream error: {error.code} — {error.message}
              </p>
            ) : (
              <ExecutionTimeline events={events} emptyHint="No events yet." />
            )
          ) : null}
          {tab === "plan" ? (
            latestPlan ? (
              <div className="space-y-2">
                {plans.map((p) => (
                  <PlanSummary
                    key={p.id}
                    plan={p}
                    isLatest={p.id === latestPlan.id}
                  />
                ))}
              </div>
            ) : (
              <EmptyState title="No plan yet" />
            )
          ) : null}
          {tab === "steps" ? (
            steps.length === 0 ? (
              <EmptyState title="No execution steps yet" />
            ) : (
              <div className="space-y-2">
                {steps.map((s) => (
                  <StepRow key={s.id} step={s} />
                ))}
              </div>
            )
          ) : null}
          {tab === "result" ? (
            agentResult ? (
              <div className="space-y-2 text-sm">
                <div className="flex items-center gap-2">
                  <Badge tone="info">{agentResult.status}</Badge>
                  <span className="text-fg-muted">
                    {agentResult.steps_executed} steps · {agentResult.tool_calls} tool calls
                  </span>
                </div>
                <p>{agentResult.summary}</p>
                {agentResult.evidence && agentResult.evidence.length > 0 ? (
                  <div>
                    <div className="text-xs font-medium mb-1">Evidence</div>
                    <EvidenceChips evidence={agentResult.evidence as never} />
                  </div>
                ) : null}
              </div>
            ) : (
              <EmptyState title="No final result yet" />
            )
          ) : null}
        </div>
      </div>
    </Dialog>
  );
}

function StepRow({ step }: { step: ExecutionStepDetail }) {
  return (
    <Card className="space-y-1">
      <div className="flex items-center gap-2 flex-wrap text-xs">
        <span className="font-mono">#{step.step_index}</span>
        <span className="font-mono">{step.tool_name ?? step.kind}</span>
        <Badge tone="neutral">{step.status}</Badge>
        {step.observation_status ? (
          <Badge tone="info">{step.observation_status}</Badge>
        ) : null}
        {step.verification_status ? (
          <Badge tone="warning">{step.verification_status}</Badge>
        ) : null}
        {step.duration_ms !== null ? (
          <span className="text-fg-muted ml-auto">
            {Math.round(step.duration_ms)}ms
          </span>
        ) : null}
      </div>
      {step.verification_summary ? (
        <p className="text-xs text-fg-muted">{step.verification_summary}</p>
      ) : null}
      {step.error ? (
        <p className="text-xs text-danger">{step.error}</p>
      ) : null}
      {step.evidence_json && step.evidence_json.length > 0 ? (
        <EvidenceChips evidence={step.evidence_json} />
      ) : null}
    </Card>
  );
}

export default function TasksPage() {
  const { data, isLoading, isError, error } = useTasks(50);
  const createTask = useCreateTask();
  const cancelTask = useCancelTask();
  const [instruction, setInstruction] = useState("");
  const [detailId, setDetailId] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!instruction.trim()) return;
    try {
      await createTask.mutateAsync(instruction.trim());
      setInstruction("");
      notify.success("Task created and queued.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to create task.");
    }
  };

  const cancel = async (publicId: string) => {
    try {
      await cancelTask.mutateAsync({ publicId });
      notify.info("Cancellation requested.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to cancel task.");
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Tasks</h1>
        <p className="text-sm text-fg-muted">
          Persistent task records with full execution history. Click a task to
          view the live event timeline, plan revisions, execution steps, and
          the final verified result.
        </p>
      </header>

      <Card>
        <form onSubmit={submit} className="flex gap-2">
          <Input
            value={instruction}
            onChange={(e) => setInstruction(e.target.value)}
            placeholder="Describe an objective (e.g. find files in Documents)"
            maxLength={20000}
          />
          <Button type="submit" variant="primary" loading={createTask.isPending}>
            <Plus size={14} /> Create
          </Button>
        </form>
      </Card>

      {isLoading ? <Spinner /> : null}
      {isError ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            {error instanceof Error ? error.message : "Failed to load tasks."}
          </p>
        </Card>
      ) : null}

      {data && data.items.length === 0 && !isLoading ? (
        <EmptyState
          title="No tasks yet"
          body="Create a task above. Every task is executed by the local agent and recorded in the audit log."
        />
      ) : null}

      {data?.items.map((task: Task) => {
        const terminal = TERMINAL.includes(task.status);
        return (
          <Card key={task.public_id} className="space-y-2">
            <div className="flex items-start justify-between gap-3">
              <button
                onClick={() => setDetailId(task.public_id)}
                className="text-left min-w-0 flex-1"
              >
                <div className="text-sm font-medium break-words">
                  {task.instruction}
                </div>
                <div className="text-xs text-fg-muted font-mono mt-1">
                  {task.public_id}
                </div>
              </button>
              <div className="flex items-center gap-2 shrink-0">
                <Badge tone={statusTone(task.status)}>{task.status}</Badge>
                <Button
                  size="sm" variant="ghost"
                  onClick={() => setDetailId(task.public_id)}
                  title="View details"
                >
                  <Activity size={14} />
                </Button>
                {!terminal ? (
                  <Button
                    size="sm" variant="ghost"
                    onClick={() => cancel(task.public_id)}
                    loading={
                      cancelTask.isPending &&
                      cancelTask.variables?.publicId === task.public_id
                    }
                  >
                    Cancel
                  </Button>
                ) : null}
              </div>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs text-fg-muted">
              <div>Created: {new Date(task.created_at).toLocaleString()}</div>
              <div>Priority: {task.priority}</div>
              <div>Max iters: {task.max_iterations}</div>
              <div>Max seconds: {task.max_seconds}</div>
            </div>
            {task.result_summary ? (
              <p className="text-sm text-fg-muted border-l-2 border-border pl-3">
                {task.result_summary}
              </p>
            ) : null}
            {task.error ? (
              <p className="text-sm text-danger border-l-2 border-danger/40 pl-3">
                {task.error}
              </p>
            ) : null}
          </Card>
        );
      })}

      {detailId ? (
        <TaskDetailDialog
          publicId={detailId}
          onClose={() => setDetailId(null)}
        />
      ) : null}
    </div>
  );
}