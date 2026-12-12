import { X } from "lucide-react";
import { useNotificationStore, type NotificationKind } from "../lib/notify";

const KIND_CLASS: Record<NotificationKind, string> = {
  info: "border-border bg-surface-muted text-fg",
  success: "border-success/40 bg-success/10 text-fg",
  warning: "border-warning/40 bg-warning/10 text-fg",
  error: "border-danger/40 bg-danger/10 text-fg",
};

export function Notifications() {
  const items = useNotificationStore((s) => s.items);
  const remove = useNotificationStore((s) => s.remove);

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm">
      {items.map((n) => (
        <div
          key={n.id}
          className={`flex items-start gap-2 border rounded-md px-3 py-2 shadow-lg ${KIND_CLASS[n.kind]}`}
          role="status"
        >
          <span className="text-sm flex-1">{n.message}</span>
          <button
            aria-label="Dismiss"
            onClick={() => remove(n.id)}
            className="text-fg-muted hover:text-fg"
          >
            <X size={16} />
          </button>
        </div>
      ))}
    </div>
  );
}