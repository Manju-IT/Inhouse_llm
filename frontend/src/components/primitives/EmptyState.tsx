import type { ReactNode } from "react";

export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body?: string;
  action?: ReactNode;
}) {
  return (
    <div className="border border-dashed border-border rounded-lg p-8 text-center">
      <h3 className="font-medium mb-1">{title}</h3>
      {body ? (
        <p className="text-sm text-fg-muted mb-3 max-w-md mx-auto">{body}</p>
      ) : null}
      {action}
    </div>
  );
}