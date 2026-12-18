import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

const TONES = {
  danger: { icon: CircleAlert, className: "border-danger/30 text-danger" },
  success: { icon: CircleCheck, className: "border-success/30 text-success" },
  warning: {
    icon: TriangleAlert,
    className: "border-warning/30 text-warning",
  },
  info: { icon: Info, className: "border-info/30 text-info" },
} as const;

/** A message about the whole form or page; icon plus text, never colour alone. */
export function Alert({
  tone,
  children,
}: {
  tone: keyof typeof TONES;
  children: ReactNode;
}) {
  const { icon: Icon, className } = TONES[tone];
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={`flex gap-2 rounded-control border bg-surface p-3 text-sm ${className}`}
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="text-ink">{children}</div>
    </div>
  );
}
