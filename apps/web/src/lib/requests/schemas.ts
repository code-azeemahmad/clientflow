import { z } from "zod";

import { MAX_TITLE } from "@/lib/templates/schemas";

import { remindersSchema } from "./reminders";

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
  reminders: remindersSchema,
});

export type RequestEditValues = z.infer<typeof requestEditSchema>;

export const REQUEST_EDIT_FIELDS = [
  "title",
  "due_date",
  "assigned_user_id",
  "reminders.interval_days",
  "reminders.overdue_interval_days",
  "reminders.max_reminders",
] as const;
