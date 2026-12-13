import { AlertTriangle, CheckCircle2, KeyRound } from "lucide-react";
import { useCredentialsBackend } from "../../api/queries";
import { Badge } from "../primitives/Badge";
import { Card } from "../primitives/Card";
import { Spinner } from "../primitives/Spinner";

export function CredentialBackendStatus() {
  const { data, isLoading, isError, error } = useCredentialsBackend();

  return (
    <Card className="space-y-2">
      <div className="flex items-center gap-2">
        <KeyRound size={16} className="text-accent" />
        <h2 className="text-sm font-semibold">Credential storage</h2>
        {data ? (
          <Badge tone={data.available ? "success" : "danger"}>
            {data.available ? "ready" : "unavailable"}
          </Badge>
        ) : null}
      </div>

      {isLoading ? <Spinner label="Checking credential backend…" /> : null}
      {isError ? (
        <p className="text-sm text-danger">
          {error instanceof Error
            ? error.message
            : "Failed to query credential backend."}
        </p>
      ) : null}

      {data ? (
        <div className="text-xs text-fg-muted space-y-1">
          <div>
            <span className="font-mono">{data.backend_name}</span>
          </div>
          {data.reason ? (
            <div className="flex items-start gap-1 text-warning">
              <AlertTriangle size={12} className="mt-0.5 shrink-0" />
              <span>{data.reason}</span>
            </div>
          ) : null}
          {data.available ? (
            <div className="flex items-center gap-1 text-success">
              <CheckCircle2 size={12} />
              <span>
                OAuth tokens are stored in the OS credential store, not in
                the database.
              </span>
            </div>
          ) : (
            <p className="text-warning">
              Integration accounts cannot be connected until credential
              storage is available. Install the{" "}
              <code className="font-mono">keyring</code> package.
            </p>
          )}
        </div>
      ) : null}
    </Card>
  );
}