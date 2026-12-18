import { progressPercent, progressText } from "@/lib/status";

/** A bar plus "3 of 7" (docs/design.md §5). */
export function ProgressBar({
  done,
  total,
  label = "Documents done",
}: {
  done: number;
  total: number;
  label?: string;
}) {
  const percent = progressPercent(done, total);
  return (
    <div className="flex min-w-32 items-center gap-2">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
        aria-valuetext={`${progressText(done, total)} done`}
        className="h-2 flex-1 overflow-hidden rounded-full bg-border"
      >
        <div className="h-full bg-brand" style={{ width: `${percent}%` }} />
      </div>
      <span className="text-xs whitespace-nowrap text-muted">
        {progressText(done, total)}
      </span>
    </div>
  );
}
