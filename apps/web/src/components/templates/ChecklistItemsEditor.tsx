"use client";

import { useFieldArray, useFormContext } from "react-hook-form";

import { Button } from "@/components/ui/Button";
import { MAX_ITEMS, NEW_ITEM, type ItemValues } from "@/lib/templates/schemas";

import { ItemFields } from "./ItemFields";
import { useDocTypeOptions } from "./useDocTypeOptions";

type ItemsForm = { items: ItemValues[] };

/**
 * The editable `items[]` of the surrounding form (template editor, "own checklist" in the new
 * request wizard): add, remove and reorder with buttons.
 */
export function ChecklistItemsEditor() {
  const { control, register, formState } = useFormContext<ItemsForm>();
  const items = useFieldArray({ control, name: "items" });
  const docTypes = useDocTypeOptions();
  const message = formState.errors.items?.message;
  return (
    <div className="flex flex-col gap-3">
      {message ? <p className="text-sm text-danger">{message}</p> : null}
      {items.fields.map((field, index) => (
        <ItemFields
          key={field.id}
          index={index}
          count={items.fields.length}
          register={register}
          errors={formState.errors}
          docTypes={docTypes.options}
          onMove={items.move}
          onRemove={items.remove}
        />
      ))}
      <div>
        <Button
          variant="secondary"
          disabled={items.fields.length >= MAX_ITEMS}
          onClick={() => items.append(NEW_ITEM)}
        >
          Add item
        </Button>
      </div>
    </div>
  );
}
