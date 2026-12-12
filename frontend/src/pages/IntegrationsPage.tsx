import { useCapabilities } from "../api/queries";
import { Badge } from "../components/primitives/Badge";
import { Card } from "../components/primitives/Card";
import { Spinner } from "../components/primitives/Spinner";

export default function IntegrationsPage() {
  const { data, isLoading, isError, error } = useCapabilities();

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Integrations</h1>
        <p className="text-sm text-fg-muted">
          External services PersonalOS AI can access with your authorization. The
          values shown are the live runtime capabilities reported by the backend.
        </p>
      </header>

      {isLoading ? <Spinner /> : null}
      {isError ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            {error instanceof Error ? error.message : "Failed to load capabilities."}
          </p>
        </Card>
      ) : null}

      {data ? (
        <Card className="space-y-3">
          <p className="text-xs text-fg-muted">
            Actual connection flows are implemented from Phase 6 onward. Any
            integration showing <span className="font-medium">not configured</span>{" "}
            is genuinely unavailable.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {Object.entries(data.integrations).map(([key, connected]) => (
              <div
                key={key}
                className="flex items-center justify-between border border-border rounded p-2"
              >
                <span className="text-sm capitalize">{key.replace("_", " ")}</span>
                <Badge tone={connected ? "success" : "neutral"}>
                  {connected ? "connected" : "not configured"}
                </Badge>
              </div>
            ))}
          </div>
        </Card>
      ) : null}
    </div>
  );
}