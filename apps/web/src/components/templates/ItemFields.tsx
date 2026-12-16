"use client";

import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import type { FieldErrors, UseFormRegister } from "react-hook-form";

import { Button } from "@/components/ui/Button";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { SelectField } from "@/components/ui/SelectField";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { TextField } from "@/components/ui/TextField";
import { MAX_TEXT, MAX_TITLE, type ItemValues } from "@/lib/templates/schemas";

export type DocTypeOption = { value: string; label: string };

type ItemsForm = { items: ItemValues[] };

/**
 * One checklist item in a form whose values hold `items[]` (template editor, new request).
 * Up/down buttons are the keyboard-friendly way to reorder (docs/design.md §6).
 */
export function ItemFields<T extends ItemsForm>({
  index,
  count,
  register,
  errors,
  docTypes,
  onMove,
  onRemove,
}: {
  index: number;
  count: number;
  register: UseFormRegister<T>;
  errors: FieldErrors<T>;
  docTypes: readonly DocTypeOption[];
  onMove: (from: number, to: number) => void;
  onRemove: (index: number) => void;
}) {
  // The generic form type is only known to hold `items`; narrow the helpers to that shape.
  const reg = register as unknown as UseFormRegister<ItemsForm>;
  const itemErrors = (errors as FieldErrors<ItemsForm>).items?.[index];
  const number = index + 1;
  return (
    <fieldset className="flex flex-col gap-3 rounded-card border border-border bg-surface p-4">
      <legend className="px-1 text-sm font-medium text-muted">
        Item {number}
      </legend>
      <div className="grid gap-3 md:grid-cols-[2fr_1fr]">
        <TextField
          label="What you need"
          maxLength={MAX_TITLE}
          error={itemErrors?.title?.message}
          {...reg(`items.${index}.title`)}
        />
        <SelectField
          label="Document type"
          options={docTypes}
          error={itemErrors?.expected_doc_type?.message}
          {...reg(`items.${index}.expected_doc_type`)}
        />
      </div>
      <TextAreaField
        label="Help for the client (optional)"
        rows={2}
        maxLength={MAX_TEXT}
        error={itemErrors?.help_text?.message}
        {...reg(`items.${index}.help_text`)}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-4">
          <CheckboxField label="Required" {...reg(`items.${index}.required`)} />
          <CheckboxField
            label="Several files allowed"
            {...reg(`items.${index}.allow_multiple`)}
          />
        </div>
        <div className="flex gap-1">
          <Button
            variant="ghost"
            aria-label={`Move item ${number} up`}
            disabled={index === 0}
            onClick={() => onMove(index, index - 1)}
          >
            <ArrowUp aria-hidden className="size-4" />
          </Button>
          <Button
            variant="ghost"
            aria-label={`Move item ${number} down`}
            disabled={index === count - 1}
            onClick={() => onMove(index, index + 1)}
          >
            <ArrowDown aria-hidden className="size-4" />
          </Button>
          <Button
            variant="ghost"
            aria-label={`Remove item ${number}`}
            disabled={count === 1}
            onClick={() => onRemove(index)}
          >
            <Trash2 aria-hidden className="size-4" />
          </Button>
        </div>
      </div>
    </fieldset>
  );
}
