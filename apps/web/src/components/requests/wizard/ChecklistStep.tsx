"use client";

import { useFormContext } from "react-hook-form";

import { ChecklistItemsEditor } from "@/components/templates/ChecklistItemsEditor";
import { Alert } from "@/components/ui/Alert";
import { SelectField } from "@/components/ui/SelectField";
import { useListTemplatesQuery } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";
import type { WizardValues } from "@/lib/requests/wizard";

/** A template's checklist (copied into the request) or the user's own items. */
export function ChecklistStep() {
  const { register, watch, setValue, getValues, formState } =
    useFormContext<WizardValues>();
  const source = watch("source");
  const templates = useListTemplatesQuery({ archived: false });
  const { errors, dirtyFields } = formState;

  const templateOptions = [
    { value: "", label: "Choose a template" },
    ...(templates.data?.items ?? []).map((template) => ({
      value: template.id,
      label: `${template.name} (${template.item_count} items)`,
    })),
  ];
  const templateField = register("template_id", {
    onChange: (event: { target: { value: string } }) => {
      // Suggest the template's name as the title until the user writes their own.
      const chosen = templates.data?.items.find(
        (t) => t.id === event.target.value,
      );
      if (!chosen) return;
      if (!getValues("title")) setValue("title", chosen.name);
      // Its usual rhythm, until the user picks one.
      if (!dirtyFields.recurrence)
        setValue("recurrence", chosen.default_recurrence);
    },
  });

  return (
    <fieldset className="flex flex-col gap-4">
      <legend className="mb-2 text-lg font-semibold">What do you need?</legend>
      <div
        role="radiogroup"
        aria-label="Checklist source"
        className="flex flex-wrap gap-4"
      >
        <label className="flex min-h-10 items-center gap-2 text-sm">
          <input
            type="radio"
            value="template"
            className="accent-brand"
            {...register("source")}
          />
          From a template
        </label>
        <label className="flex min-h-10 items-center gap-2 text-sm">
          <input
            type="radio"
            value="custom"
            className="accent-brand"
            {...register("source")}
          />
          Write my own checklist
        </label>
      </div>

      {source === "template" ? (
        <div className="flex max-w-md flex-col gap-2">
          {templates.error ? (
            <Alert tone="danger">{errorMessage(templates.error)}</Alert>
          ) : null}
          <SelectField
            label="Template"
            options={templateOptions}
            error={errors.template_id?.message}
            {...templateField}
          />
          <p className="text-xs text-muted">
            The request gets its own copy: later template edits don&apos;t
            change it.
          </p>
        </div>
      ) : (
        <ChecklistItemsEditor />
      )}
    </fieldset>
  );
}
