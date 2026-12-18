import { z } from "zod";

import type { RequestCreate } from "@/lib/api/generated";
import { addDays } from "@/lib/format";
import {
  itemSchema,
  MAX_ITEMS,
  NEW_ITEM,
  toItemBody,
} from "@/lib/templates/schemas";

import { DEFAULT_REMINDERS, dueDate, requestTitle } from "./schemas";

export const DEFAULT_DUE_DAYS = 14;
const OPTIONAL_DATE = /^(\d{4}-\d{2}-\d{2})?$/;

export const wizardSchema = z
  .object({
    client_id: z.string().min(1, "Choose a client."),
    source: z.enum(["template", "custom"]),
    template_id: z.string(),
    // Checked in superRefine, and only for an own checklist: with a template the item
    // fields are hidden and must not block the step.
    items: z.array(
      z.object({
        title: z.string(),
        help_text: z.string(),
        expected_doc_type: z.string(),
        required: z.boolean(),
        allow_multiple: z.boolean(),
      }),
    ),
    title: requestTitle,
    due_date: dueDate,
    period_start: z.string().regex(OPTIONAL_DATE, "Enter a date."),
    period_end: z.string().regex(OPTIONAL_DATE, "Enter a date."),
    assigned_user_id: z.string(),
    reminders_enabled: z.boolean(),
    // Checked in superRefine, and only while reminders are on: the field is hidden otherwise.
    interval_days: z.union([z.number(), z.nan()]),
  })
  .superRefine((values, context) => {
    if (values.source === "template" && !values.template_id) {
      context.addIssue({
        code: "custom",
        path: ["template_id"],
        message: "Choose a template.",
      });
    }
    if (values.source === "custom") checkItems(values.items, context);
    if (values.reminders_enabled) checkInterval(values.interval_days, context);
    if (values.period_end && !values.period_start) {
      context.addIssue({
        code: "custom",
        path: ["period_start"],
        message: "Enter when the period starts.",
      });
    }
    if (
      values.period_start &&
      values.period_end &&
      values.period_end < values.period_start
    ) {
      context.addIssue({
        code: "custom",
        path: ["period_end"],
        message: "The period must end on or after its start.",
      });
    }
  });

export type WizardValues = z.infer<typeof wizardSchema>;

export const MIN_INTERVAL_DAYS = 1;
export const MAX_INTERVAL_DAYS = 30;

const intervalSchema = z
  .number({ error: "Enter a number of days." })
  .int("Use whole days.")
  .min(MIN_INTERVAL_DAYS, `At least ${MIN_INTERVAL_DAYS} day.`)
  .max(MAX_INTERVAL_DAYS, `At most ${MAX_INTERVAL_DAYS} days.`);

function checkInterval(days: number, context: z.RefinementCtx): void {
  const issue = intervalSchema.safeParse(days).error?.issues[0];
  if (issue) {
    context.addIssue({
      code: "custom",
      path: ["interval_days"],
      message: issue.message,
    });
  }
}

function checkItems(
  items: WizardValues["items"],
  context: z.RefinementCtx,
): void {
  if (items.length === 0 || items.length > MAX_ITEMS) {
    context.addIssue({
      code: "custom",
      path: ["items"],
      message: `Add between 1 and ${MAX_ITEMS} items.`,
    });
  }
  for (const [index, item] of items.entries()) {
    for (const issue of itemSchema.safeParse(item).error?.issues ?? []) {
      context.addIssue({
        code: "custom",
        path: ["items", index, ...issue.path],
        message: issue.message,
      });
    }
  }
}

export const STEPS = [
  { id: "client", label: "Client", fields: ["client_id"] },
  { id: "checklist", label: "Checklist", fields: ["template_id", "items"] },
  {
    id: "details",
    label: "Dates and reminders",
    fields: [
      "title",
      "due_date",
      "period_start",
      "period_end",
      "assigned_user_id",
      "interval_days",
    ],
  },
  { id: "review", label: "Review", fields: [] },
] as const satisfies readonly {
  id: string;
  label: string;
  fields: readonly (keyof WizardValues)[];
}[];

export function wizardDefaults(today: string, clientId = ""): WizardValues {
  return {
    client_id: clientId,
    source: "template",
    template_id: "",
    items: [NEW_ITEM],
    title: "",
    due_date: addDays(today, DEFAULT_DUE_DAYS),
    period_start: "",
    period_end: "",
    assigned_user_id: "",
    reminders_enabled: DEFAULT_REMINDERS.enabled,
    interval_days: DEFAULT_REMINDERS.interval_days,
  };
}

/** The API takes exactly one of `template_id` and `items`. */
export function toRequestCreate(values: WizardValues): RequestCreate {
  const source =
    values.source === "template"
      ? { template_id: values.template_id }
      : { items: values.items.map(toItemBody) };
  return {
    client_id: values.client_id,
    ...source,
    title: values.title.trim(),
    due_date: values.due_date,
    period_start: values.period_start || null,
    period_end: values.period_end || null,
    assigned_user_id: values.assigned_user_id || null,
    reminders: {
      ...DEFAULT_REMINDERS,
      enabled: values.reminders_enabled,
      // Off: whatever is in the hidden field does not matter; keep the API's default.
      interval_days: values.reminders_enabled
        ? values.interval_days
        : DEFAULT_REMINDERS.interval_days,
    },
  };
}

/** Which step shows an API field error (`items.3.title`, `reminders.interval_days`, …). */
export function stepOfField(field: string): number {
  const name =
    field.split(".")[0] === "reminders" ? "interval_days" : field.split(".")[0];
  const index = STEPS.findIndex((step) =>
    (step.fields as readonly string[]).includes(name ?? ""),
  );
  return index === -1 ? STEPS.length - 1 : index;
}

/** API field names → form field names, for applyServerErrors. */
export function formField(field: string): string {
  return field.startsWith("reminders.") ? "interval_days" : field;
}
