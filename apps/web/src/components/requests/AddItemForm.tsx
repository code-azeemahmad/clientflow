"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ItemFields } from "@/components/templates/ItemFields";
import { useDocTypeOptions } from "@/components/templates/useDocTypeOptions";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { useAddItemMutation } from "@/lib/api/generated";
import { applyServerErrors, zodResolver } from "@/lib/forms";
import {
  MAX_ITEMS,
  NEW_ITEM,
  itemSchema,
  toItemBody,
  type ItemValues,
} from "@/lib/templates/schemas";

const schema = z.object({ items: z.tuple([itemSchema]) });
type Values = { items: [ItemValues] };
const FIELDS = [
  "items.0.title",
  "items.0.help_text",
  "items.0.expected_doc_type",
] as const;

/** Add one item to the end of the checklist (the API puts it last). */
export function AddItemForm({
  requestId,
  count,
}: {
  requestId: string;
  count: number;
}) {
  const [open, setOpen] = useState(false);
  const [add] = useAddItemMutation();
  const [formError, setFormError] = useState<string>();
  const docTypes = useDocTypeOptions();
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { items: [NEW_ITEM] },
  });

  if (count >= MAX_ITEMS) {
    return (
      <p className="text-sm text-muted">
        This checklist has the most items allowed.
      </p>
    );
  }
  if (!open) {
    return (
      <div>
        <Button variant="secondary" onClick={() => setOpen(true)}>
          Add item
        </Button>
      </div>
    );
  }

  async function save(values: Values) {
    setFormError(undefined);
    try {
      await add({
        requestId,
        templateItemIn: toItemBody(values.items[0]),
      }).unwrap();
      reset({ items: [NEW_ITEM] });
      setOpen(false);
    } catch (error) {
      // The API names the item's fields without the `items.0.` prefix.
      const text = applyServerErrors(prefixed(error), setError, FIELDS);
      setFormError(text);
    }
  }

  return (
    <form
      noValidate
      onSubmit={handleSubmit(save)}
      className="flex flex-col gap-3"
    >
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <ItemFields
        index={0}
        count={1}
        register={register}
        errors={errors}
        docTypes={docTypes.options}
        onMove={() => undefined}
        onRemove={() => undefined}
      />
      <div className="flex gap-2">
        <Button type="submit" loading={isSubmitting}>
          Add to checklist
        </Button>
        <Button variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** `{data: {errors: [{field: "title"}]}}` → field `items.0.title`, for this one-item form. */
function prefixed(error: unknown): unknown {
  if (typeof error !== "object" || error === null || !("data" in error))
    return error;
  const data = error.data as { errors?: { field: string }[] } | null;
  if (!data?.errors) return error;
  return {
    ...error,
    data: {
      ...data,
      errors: data.errors.map((item) => ({
        ...item,
        field: `items.0.${item.field}`,
      })),
    },
  };
}
