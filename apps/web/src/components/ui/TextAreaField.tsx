import { useId, type ComponentProps } from "react";

type TextAreaFieldProps = ComponentProps<"textarea"> & {
  label: string;
  error?: string;
  hint?: string;
};

/** Label, textarea, hint and error, linked for screen readers (as TextField). */
export function TextAreaField({
  label,
  error,
  hint,
  id,
  className = "",
  ...props
}: TextAreaFieldProps) {
  const generated = useId();
  const inputId = id ?? generated;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={inputId} className="text-sm font-medium">
        {label}
      </label>
      <textarea
        rows={3}
        {...props}
        id={inputId}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`rounded-control border bg-surface px-3 py-2 text-base sm:text-sm ${error ? "border-danger" : "border-border"} ${className}`}
      />
      {hint ? (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="text-xs text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
