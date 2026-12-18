import { Check } from "lucide-react";

import { STEPS } from "@/lib/requests/wizard";

/** Where the user is; finished steps can be revisited. */
export function Stepper({
  current,
  onSelect,
}: {
  current: number;
  onSelect: (index: number) => void;
}) {
  return (
    <ol aria-label="Steps" className="flex flex-wrap gap-2">
      {STEPS.map((step, index) => {
        const done = index < current;
        const active = index === current;
        const label = (
          <>
            <span
              aria-hidden
              className={`flex size-6 items-center justify-center rounded-full text-xs font-semibold ${
                active
                  ? "bg-brand text-white"
                  : done
                    ? "bg-brand-soft text-ink"
                    : "border border-border text-muted"
              }`}
            >
              {done ? <Check className="size-3.5" /> : index + 1}
            </span>
            <span className={active ? "font-medium" : "text-muted"}>
              {step.label}
            </span>
            {done ? <span className="sr-only">(done)</span> : null}
          </>
        );
        return (
          <li key={step.id} aria-current={active ? "step" : undefined}>
            {done ? (
              <button
                type="button"
                onClick={() => onSelect(index)}
                className="flex min-h-10 items-center gap-2 rounded-control px-2 text-sm hover:bg-canvas"
              >
                {label}
              </button>
            ) : (
              <span className="flex min-h-10 items-center gap-2 px-2 text-sm">
                {label}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
