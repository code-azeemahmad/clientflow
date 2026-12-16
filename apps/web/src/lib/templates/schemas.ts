import { z } from "zod";

import type {
  TemplateIn,
  TemplateItemIn,
  TemplateOut,
} from "@/lib/api/generated";

/** Mirrors the API caps (apps/api/app/modules/templates/schemas.py); the API has the last word. */
export const MAX_ITEMS = 50;
export const MAX_NAME = 120;
export const MAX_TITLE = 200;
export const MAX_TEXT = 1000;

export const RECURRENCES = [
  { value: "none", label: "One-off" },
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "annual", label: "Yearly" },
] as const;

export const itemSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Enter what you need from the client.")
    .max(MAX_TITLE, `Use at most ${MAX_TITLE} characters.`),
  help_text: z
    .string()
    .trim()
    .max(MAX_TEXT, `Use at most ${MAX_TEXT} characters.`),
  expected_doc_type: z.string().min(1),
  required: z.boolean(),
  allow_multiple: z.boolean(),
});

export const templateSchema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "Give the template a name.")
    .max(MAX_NAME, `Use at most ${MAX_NAME} characters.`),
  description: z
    .string()
    .trim()
    .max(MAX_TEXT, `Use at most ${MAX_TEXT} characters.`),
  default_recurrence: z.enum(["none", "monthly", "quarterly", "annual"]),
  items: z
    .array(itemSchema)
    .min(1, "Add at least one item.")
    .max(MAX_ITEMS, `A checklist has at most ${MAX_ITEMS} items.`),
});

export type ItemValues = z.infer<typeof itemSchema>;
export type TemplateValues = z.infer<typeof templateSchema>;

export const NEW_ITEM: ItemValues = {
  title: "",
  help_text: "",
  expected_doc_type: "other",
  required: true,
  allow_multiple: true,
};

/** Blank help text goes to the API as null. */
export function toItemBody(item: ItemValues): TemplateItemIn {
  return { ...item, help_text: item.help_text || null };
}

export function toTemplateBody(values: TemplateValues): TemplateIn {
  return {
    name: values.name,
    description: values.description || null,
    default_recurrence: values.default_recurrence,
    items: values.items.map(toItemBody),
  };
}

/** Every field the API may name in `errors[]`, for applyServerErrors. */
export function templateFields(itemCount: number) {
  const itemFields = Array.from({ length: itemCount }, (_, index) =>
    (["title", "help_text", "expected_doc_type"] as const).map(
      (name) => `items.${index}.${name}` as const,
    ),
  ).flat();
  return [
    "name",
    "description",
    "default_recurrence",
    "items",
    ...itemFields,
  ] as const;
}

/** Form values for a stored template, or a blank one with a single empty item. */
export function templateValues(template?: TemplateOut): TemplateValues {
  if (!template) {
    return {
      name: "",
      description: "",
      default_recurrence: "none",
      items: [NEW_ITEM],
    };
  }
  return {
    name: template.name,
    description: template.description ?? "",
    default_recurrence: template.default_recurrence,
    items: template.items.map((item) => ({
      title: item.title,
      help_text: item.help_text ?? "",
      expected_doc_type: item.expected_doc_type,
      required: item.required,
      allow_multiple: item.allow_multiple,
    })),
  };
}
