import { useHealth } from "../api/queries";

export function StatusIndicator() {
  const { data, isError, isLoading } = useHealth();

  let label = "Connecting…";
  let dot = "bg-warning";

  if (isLoading) {
    label = "Connecting…";
    dot = "bg-warning";
  } else if (isError || !data) {
    label = "Backend offline";
    dot = "bg-danger";
  } else {
    const updated = data.agent_build === "phase12-composed-mail-20261218";
    label = updated ? "Local · Phase 12" : `Local · v${data.version} (older backend)`;
    dot = updated ? "bg-success" : "bg-warning";
    if (data.task_runner_active === false) {
      label = "Backend online · agent worker stopped";
      dot = "bg-warning";
    }
  }

  return (
    <div className="flex items-center gap-2 text-xs text-fg-muted">
      <span className={`w-2 h-2 rounded-full ${dot}`} />
      <span>{label}</span>
    </div>
  );
}