import { Loader2, Play, Square, RefreshCw } from "lucide-react";
import type { IndexRun, KnowledgeStatus } from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";

function statusTone(status: string): BadgeTone {
  switch (status) {
    case "completed": return "success";
    case "failed": return "danger";
    case "cancelled": return "neutral";
    case "running": return "info";
    default: return "neutral";
  }
}

function runTone(run: IndexRun): BadgeTone {
  if (run.status === "completed") {
    return run.error ? "warning" : "success";
  }
  return statusTone(run.status);
}

function ProgressBar({ processed, total }: { processed: number; total: number }) {
  const pct = total > 0 ? Math.min(100, (processed / total) * 100) : 0;
  return (
    <div className="h-2 w-full bg-surface-muted rounded overflow-hidden">
      <div className="h-full bg-accent transition-all" style={{ width: `${pct}%` }} />
    </div>
  );
}

interface Props {
  status: KnowledgeStatus | undefined;
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  isStarting: boolean;
  isCancelling: boolean;
  onStart: (rebuild?: boolean) => void;
  onCancel: () => void;
  onRefresh: () => void;
  isRefreshing?: boolean;
}

export function IndexStatusCard({
  status, isLoading, isError, errorMessage,
  isStarting, isCancelling, onStart, onCancel, onRefresh, isRefreshing,
}: Props) {
  const current = status?.current_run ?? null;
  const latest = status?.latest_run ?? null;
  const running = status?.running === true;

  return (
    <Card className="space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold">Index status</h2>
          {running ? (
            <Badge tone="info">
              <Loader2 size={10} className="animate-spin mr-1" /> running
            </Badge>
          ) : latest ? (
            <Badge tone={runTone(latest)}>
              last: {latest.status}
            </Badge>
          ) : (
            <Badge tone="neutral">no runs yet</Badge>
          )}
        </div>
        <div className="flex gap-1">
          <Button
            size="sm" variant="ghost"
            onClick={onRefresh}
            loading={isRefreshing}
          >
            <RefreshCw size={12} /> Refresh
          </Button>
          {running ? (
            <Button
              size="sm" variant="danger"
              onClick={onCancel}
              loading={isCancelling}
            >
              <Square size={12} /> Cancel
            </Button>
          ) : (
            <>
              <Button
                size="sm" variant="primary"
                onClick={() => onStart(false)}
                loading={isStarting}
              >
                <Play size={12} /> Start
              </Button>
              <Button
                size="sm" variant="secondary"
                onClick={() => onStart(true)}
              >
                Rebuild
              </Button>
            </>
          )}
        </div>
      </div>

      {isLoading ? (
        <p className="text-xs text-fg-muted">Loading…</p>
      ) : isError ? (
        <p className="text-xs text-danger">{errorMessage ?? "Failed to load status."}</p>
      ) : null}

      {current ? (
        <div className="space-y-2">
          <ProgressBar
            processed={current.processed_files}
            total={current.total_files}
          />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs text-fg-muted">
            <div>Processed: {current.processed_files}</div>
            <div>Indexed: {current.indexed_count}</div>
            <div>Skipped: {current.skipped_count}</div>
            <div>Failed: {current.failed_count}</div>
            <div>Deleted: {current.deleted_count}</div>
            <div>Chunks: {current.chunks_written}</div>
          </div>
          {current.current_path ? (
            <p className="text-xs text-fg-muted font-mono break-all">
              {current.current_path}
            </p>
          ) : null}
        </div>
      ) : latest ? (
        <div className="space-y-1 text-xs text-fg-muted">
          <div className="flex items-center gap-2 flex-wrap">
            <span>Last run finished {latest.finished_at ? new Date(latest.finished_at).toLocaleString() : "—"}</span>
            <span>· processed {latest.processed_files} files</span>
            <span>· indexed {latest.indexed_count}</span>
            <span>· deleted {latest.deleted_count}</span>
            <span>· chunks {latest.chunks_written}</span>
          </div>
          {latest.error ? (
            <p className="text-danger">{latest.error}</p>
          ) : null}
        </div>
      ) : null}
    </Card>
  );
}