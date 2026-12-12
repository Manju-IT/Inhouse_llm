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
    label = `Local · v${data.version}`;
    dot = "bg-success";
  }

  return (
    <div className="flex items-center gap-2 text-xs text-fg-muted">
      <span className={`w-2 h-2 rounded-full ${dot}`} />
      <span>{label}</span>
    </div>
  );
}