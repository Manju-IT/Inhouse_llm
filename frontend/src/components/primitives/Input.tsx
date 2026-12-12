import { forwardRef, type InputHTMLAttributes } from "react";
import clsx from "clsx";

export const Input = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement>
>(function Input({ className, ...rest }, ref) {
  return (
    <input
      ref={ref}
      className={clsx(
        "w-full px-3 py-1.5 rounded-md border border-border bg-surface text-fg placeholder:text-fg-muted/60 focus:outline-none focus:ring-2 focus:ring-accent/40",
        className,
      )}
      {...rest}
    />
  );
});