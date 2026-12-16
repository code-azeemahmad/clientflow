import type { ReactNode } from "react";

/** A white card on the canvas (docs/design.md §2). */
export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`rounded-card border border-border bg-surface p-4 shadow-card ${className}`}
    >
      {children}
    </div>
  );
}

/** Shown where a list has nothing to show; says what to do next when there is something. */
export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-card border border-dashed border-border bg-surface p-6 text-center text-sm text-muted">
      {children}
    </div>
  );
}
