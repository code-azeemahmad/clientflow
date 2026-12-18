import type { StatusView, Tone } from "@/lib/status";

export const TONE_TEXT: Record<Tone, string> = {
  muted: "border-border text-muted",
  info: "border-info/30 text-info",
  success: "border-success/30 text-success",
  danger: "border-danger/30 text-danger",
  warning: "border-warning/30 text-warning",
  brand: "border-brand/30 text-brand",
};

/** Icon plus label: status is never shown by colour alone (docs/design.md §2). */
export function StatusPill({ view }: { view: StatusView }) {
  const Icon = view.icon;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border bg-surface px-2 py-0.5 text-xs font-medium whitespace-nowrap ${TONE_TEXT[view.tone]}`}
    >
      <Icon
        aria-hidden
        className={
          view.spin
            ? "size-3.5 animate-spin motion-reduce:animate-none"
            : "size-3.5"
        }
      />
      {view.label}
    </span>
  );
}
