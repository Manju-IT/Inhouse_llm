import { Clock } from "lucide-react";

export function UnavailableState({
  title,
  phase,
  body,
}: {
  title: string;
  phase: string;
  body: string;
}) {
  return (
    <div className="border border-border rounded-lg p-6 bg-surface-muted/40">
      <div className="flex items-start gap-3">
        <Clock size={20} className="text-warning mt-0.5 shrink-0" />
        <div>
          <h3 className="font-semibold">{title}</h3>
          <p className="text-xs text-warning mt-0.5 mb-2">{phase}</p>
          <p className="text-sm text-fg-muted">{body}</p>
        </div>
      </div>
    </div>
  );
}