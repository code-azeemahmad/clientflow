import { useId, type ComponentProps } from "react";

type CheckboxFieldProps = Omit<ComponentProps<"input">, "type"> & {
  label: string;
};

export function CheckboxField({ label, id, ...props }: CheckboxFieldProps) {
  const generated = useId();
  const inputId = id ?? generated;
  return (
    <div className="flex min-h-10 items-center gap-2">
      <input
        {...props}
        id={inputId}
        type="checkbox"
        className="size-4 accent-brand"
      />
      <label htmlFor={inputId} className="text-sm">
        {label}
      </label>
    </div>
  );
}
