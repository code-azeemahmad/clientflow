import { z } from "zod";

import { MAX_TITLE } from "@/lib/templates/schemas";

/** Mirrors the API caps (apps/api/app/modules/requests/schemas.py); the API has the last word. */
export const MAX_NOTE = 1000;
export const MAX_DUE_YEARS = 2;

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

export const requestTitle = z
  .string()
  .trim()
  .min(1, "Give the request a title.")
  .max(MAX_TITLE, `Use at most ${MAX_TITLE} characters.`);

export const dueDate = z.string().regex(ISO_DATE, "Choose a due date.");

export const requestEditSchema = z.object({
  title: requestTitle,
  due_date: dueDate,
  assigned_user_id: z.string(),
});

export type RequestEditValues = z.infer<typeof requestEditSchema>;

export const REQUEST_EDIT_FIELDS = [
  "title",
  "due_date",
  "assigned_user_id",
] as const;

/** Reminder defaults shown in the form; the API applies the same when they are left out. */
export const DEFAULT_REMINDERS = {
  enabled: true,
  interval_days: 3,
  overdue_interval_days: 2,
  send_on_due_date: true,
  max_reminders: 6,
} as const;
