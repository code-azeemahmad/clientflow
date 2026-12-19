import { z } from "zod";

import type { Reminders, RequestCreate } from "@/lib/api/generated";
import { addDays } from "@/lib/format";
import {
  itemSchema,
  MAX_ITEMS,
  NEW_ITEM,
  toItemBody,
} from "@/lib/templates/schemas";

import { dueDateProblem, type Every } from "./recurrence";
import {
  DEFAULT_REMINDERS,
  remindersSchema,
  toReminderValues,
  toRemindersBody,
} from "./reminders";
import { dueDate, requestTitle } from "./schemas";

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
    recurrence: z.enum(["none", "monthly", "quarterly", "annual"]),
    reminders: remindersSchema,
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
    if (values.recurrence !== "none") {
      checkRecurrence(values, values.recurrence, context);
      return; // the period's end follows from its start: the field is hidden
    }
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

function checkRecurrence(
  values: { period_start: string; due_date: string },
  every: Every,
  context: z.RefinementCtx,
): void {
  if (!values.period_start) {
    context.addIssue({
      code: "custom",
      path: ["period_start"],
      message: "Enter when the first period starts.",
    });
    return;
  }
  const problem = dueDateProblem(values.period_start, every, values.due_date);
  if (values.due_date && problem) {
    context.addIssue({ code: "custom", path: ["due_date"], message: problem });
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
      "recurrence",
      "reminders",
    ],
  },
  { id: "review", label: "Review", fields: [] },
] as const satisfies readonly {
  id: string;
  label: string;
  fields: readonly (keyof WizardValues)[];
}[];

export function wizardDefaults(
  today: string,
  clientId = "",
  reminders: Reminders = DEFAULT_REMINDERS,
): WizardValues {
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
    recurrence: "none",
    reminders: toReminderValues(reminders),
  };
}

/** The API takes exactly one of `template_id` and `items`. */
export function toRequestCreate(
  values: WizardValues,
  sendNow = false,
): RequestCreate {
  const source =
    values.source === "template"
      ? { template_id: values.template_id }
      : { items: values.items.map(toItemBody) };
  const repeats = values.recurrence === "none" ? null : values.recurrence;
  return {
    client_id: values.client_id,
    ...source,
    title: values.title.trim(),
    due_date: values.due_date,
    period_start: values.period_start || null,
    period_end: repeats ? null : values.period_end || null,
    assigned_user_id: values.assigned_user_id || null,
    recurrence: repeats ? { every: repeats } : null,
    reminders: toRemindersBody(values.reminders),
    send_now: sendNow,
  };
}

/** Which step shows an API field error (`items.3.title`, `reminders.interval_days`, …). */
export function stepOfField(field: string): number {
  const name = field.split(".")[0];
  const index = STEPS.findIndex((step) =>
    (step.fields as readonly string[]).includes(name ?? ""),
  );
  return index === -1 ? STEPS.length - 1 : index;
}
