import Link from "next/link";

import type { Tone } from "@/lib/status";

const ACCENT: Record<Tone, string> = {
  muted: "border-l-border",
  info: "border-l-info",
  success: "border-l-success",
  danger: "border-l-danger",
  warning: "border-l-warning",
  brand: "border-l-brand",
};

/** One count; the coloured edge is decoration, the label carries the meaning. */
export function StatCard({
  label,
  value,
  hint,
  tone,
  href,
}: {
  label: string;
  value: number | string;
  hint: string;
  tone: Tone;
  href?: string; // where to act on it
}) {
  return (
    <div
      className={`flex flex-col gap-1 rounded-card border border-l-4 border-border bg-surface p-4 shadow-card ${ACCENT[tone]}`}
    >
      <dt className="text-sm font-medium text-muted">
        {href ? (
          <Link href={href} className="text-brand underline underline-offset-2">
            {label}
          </Link>
        ) : (
          label
        )}
      </dt>
      <dd className="text-3xl font-semibold tabular-nums">{value}</dd>
      <dd className="text-xs text-muted">{hint}</dd>
    </div>
  );
}
