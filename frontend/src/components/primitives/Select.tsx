import { forwardRef, type SelectHTMLAttributes } from "react";
import clsx from "clsx";

export const Select = forwardRef<
  HTMLSelectElement,
  SelectHTMLAttributes<HTMLSelectElement>
>(function Select({ className, children, ...rest }, ref) {
  return (
    <select
      ref={ref}
      className={clsx(
        "w-full px-3 py-1.5 rounded-md border border-border bg-surface text-fg focus:outline-none focus:ring-2 focus:ring-accent/40",
        className,
      )}
      {...rest}
    >
      {children}
    </select>
  );
});