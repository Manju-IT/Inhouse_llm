import clsx from "clsx";
import type { HTMLAttributes } from "react";

export function Card({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={clsx(
        "border border-border rounded-lg bg-surface-muted/40 p-4",
        className,
      )}
      {...rest}
    />
  );
}