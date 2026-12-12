import { useAuditEvents } from "../api/queries";
import { Badge, type BadgeTone } from "../components/primitives/Badge";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Spinner } from "../components/primitives/Spinner";
import type { AuditSeverity } from "../api/types";

function severityTone(s: AuditSeverity): BadgeTone {
  switch (s) {
    case "error":
    case "critical":
      return "danger";
    case "warning":
      return "warning";
    default:
      return "neutral";
  }
}

export default function AuditPage() {
  const { data, isLoading, isError, error } = useAuditEvents(200);

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Audit Log</h1>
        <p className="text-sm text-fg-muted">
          Append-only record of security and activity events. Secrets are redacted
          before persisting.
        </p>
      </header>

      {isLoading ? <Spinner /> : null}
      {isError ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            {error instanceof Error ? error.message : "Failed to load audit events."}
          </p>
        </Card>
      ) : null}

      {data && data.items.length === 0 ? (
        <EmptyState
          title="No audit events yet"
          body="Events appear here as you use the application."
        />
      ) : null}

      {data?.items.map((event) => (
        <Card key={event.id} className="space-y-1">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 flex-wrap">
              <Badge tone={severityTone(event.severity)}>{event.severity}</Badge>
              <span className="text-sm font-medium">{event.category}</span>
              <span className="text-sm text-fg-muted">·</span>
              <span className="text-sm">{event.action}</span>
            </div>
            <span className="text-xs text-fg-muted whitespace-nowrap">
              {new Date(event.created_at).toLocaleString()}
            </span>
          </div>
          {event.message ? (
            <p className="text-sm text-fg-muted">{event.message}</p>
          ) : null}
          {event.request_id ? (
            <p className="text-xs text-fg-muted font-mono">
              req: {event.request_id}
            </p>
          ) : null}
        </Card>
      ))}
    </div>
  );
}