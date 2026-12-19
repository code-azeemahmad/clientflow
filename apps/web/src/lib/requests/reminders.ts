/** Reminder settings: the same fields in the wizard, on a request and in Settings. */
import { z } from "zod";

import type { Reminders, RemindersUpdate } from "@/lib/api/generated";

export const MAX_INTERVAL_DAYS = 30;
export const MAX_REMINDERS = 20;

/** What the API uses until a practice sets its own (apps/api/app/modules/reminders/schemas.py). */
export const DEFAULT_REMINDERS = {
  enabled: true,
  interval_days: 3,
  overdue_interval_days: 2,
  send_on_due_date: true,
  max_reminders: 6,
} as const;

const whole = z.number({ error: "Enter a number." }).int("Use a whole number.");
const interval = whole
  .min(1, "At least 1 day.")
  .max(MAX_INTERVAL_DAYS, `At most ${MAX_INTERVAL_DAYS} days.`);

const NUMBERS = {
  interval_days: interval,
  overdue_interval_days: interval,
  max_reminders: whole
    .min(0, "Use 0 or more.")
    .max(MAX_REMINDERS, `At most ${MAX_REMINDERS}.`),
} as const;

const numberInput = z.union([z.number(), z.nan()]); // NaN: the field is empty

export const remindersSchema = z
  .object({
    enabled: z.boolean(),
    interval_days: numberInput,
    overdue_interval_days: numberInput,
    send_on_due_date: z.boolean(),
    max_reminders: numberInput,
  })
  .superRefine((values, context) => {
    if (!values.enabled) return; // the other fields are hidden
    for (const [name, rule] of Object.entries(NUMBERS)) {
      const value = values[name as keyof typeof NUMBERS];
      const issue = rule.safeParse(value).error?.issues[0];
      if (issue) {
        context.addIssue({
          code: "custom",
          path: [name],
          message: issue.message,
        });
      }
    }
  });

export type ReminderValues = z.infer<typeof remindersSchema>;

export function toReminderValues(reminders: Reminders): ReminderValues {
  return { ...DEFAULT_REMINDERS, ...reminders };
}

/** Off: the hidden fields may hold anything, so only the switch is sent. */
export function toRemindersBody(values: ReminderValues): RemindersUpdate {
  return values.enabled ? values : { enabled: false };
}

export function sameReminders(a: ReminderValues, b: ReminderValues): boolean {
  if (!a.enabled && !b.enabled) return true;
  return (Object.keys(DEFAULT_REMINDERS) as (keyof ReminderValues)[]).every(
    (name) => a[name] === b[name],
  );
}

const days = (count: number) => (count === 1 ? "day" : `${count} days`);

/** "Every 3 days, at most 6; every 2 days once overdue". */
export function describeReminders(reminders: Reminders): string {
  const values = toReminderValues(reminders);
  if (!values.enabled || values.max_reminders === 0) return "Off";
  const overdue =
    values.overdue_interval_days === values.interval_days
      ? ""
      : `; every ${days(values.overdue_interval_days)} once overdue`;
  return `Every ${days(values.interval_days)}, at most ${values.max_reminders}${overdue}`;
}
