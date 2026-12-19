// Adapted from shadcn/ui's New York Input
import type { ComponentProps } from "react";
import { cn } from "../../lib/utils";
export function Input({ className, type, ...props }: ComponentProps<"input">) {
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "w-full min-w-0 rounded-lg border bg-white px-3 shadow-xs transition-colors disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
