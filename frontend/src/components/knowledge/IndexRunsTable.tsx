import type { IndexRun } from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Card } from "../primitives/Card";
import { EmptyState } from "../primitives/EmptyState";
import { Spinner } from "../primitives/Spinner";

function statusTone(status: string): BadgeTone {
  switch (status) {
    case "completed": return "success";
    case "failed": return "danger";
    case "cancelled": return "neutral";
    case "running": return "info";
    default: return "neutral";
  }
}

function fmtBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

interface Props {
  runs: IndexRun[] | undefined;
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
}

export function IndexRunsTable({ runs, isLoading, isError, errorMessage }: Props) {
  return (
    <Card className="space-y-2">
      <h2 className="text-sm font-semibold">Recent runs</h2>
      {isLoading ? <Spinner label="Loading runs…" /> : null}
      {isError ? (
        <p className="text-sm text-danger">
          {errorMessage ?? "Failed to load index runs."}
        </p>
      ) : null}
      {!isLoading && !isError && (!runs || runs.length === 0) ? (
        <EmptyState
          title="No indexing runs yet"
          body="Start an index pass above, or wait for the watcher to pick up changes automatically."
        />
      ) : null}
      {runs && runs.length > 0 ? (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-fg-muted text-left">
              <tr>
                <th className="py-1 pr-2">#</th>
                <th className="py-1 pr-2">Status</th>
                <th className="py-1 pr-2">Started</th>
                <th className="py-1 pr-2">Finished</th>
                <th className="py-1 pr-2">Processed</th>
                <th className="py-1 pr-2">Indexed</th>
                <th className="py-1 pr-2">Deleted</th>
                <th className="py-1 pr-2">Chunks</th>
                <th className="py-1 pr-2">Bytes</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id} className="border-t border-border">
                  <td className="py-1 pr-2 font-mono">{run.id}</td>
                  <td className="py-1 pr-2">
                    <Badge tone={statusTone(run.status)}>{run.status}</Badge>
                  </td>
                  <td className="py-1 pr-2">
                    {new Date(run.started_at).toLocaleString()}
                  </td>
                  <td className="py-1 pr-2">
                    {run.finished_at
                      ? new Date(run.finished_at).toLocaleString()
                      : "—"}
                  </td>
                  <td className="py-1 pr-2">{run.processed_files}</td>
                  <td className="py-1 pr-2">{run.indexed_count}</td>
                  <td className="py-1 pr-2">{run.deleted_count}</td>
                  <td className="py-1 pr-2">{run.chunks_written}</td>
                  <td className="py-1 pr-2">{fmtBytes(run.processed_bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Card>
  );
}