/** Recurring requests (D-45). Mirrors apps/api/app/modules/recurrence/periods.py for hints and
 * early checks; the API has the last word. */
import type { RecurrenceOut } from "@/lib/api/generated";
import { addDays, formatDay } from "@/lib/format";

export type Every = RecurrenceOut["every"];

const MONTHS: Record<Every, number> = { monthly: 1, quarterly: 3, annual: 12 };
export const MAX_DUE_AFTER_PERIOD = 90;

export const EVERY_LABEL: Record<Every, string> = {
  monthly: "Monthly",
  quarterly: "Quarterly",
  annual: "Yearly",
};

/** The last day of the period that starts on `start` ("2027-01-01", quarterly: 31 March). */
export function periodEnd(start: string, every: Every): string {
  const [year = 0, month = 0, day = 0] = start.split("-").map(Number);
  const target = month - 1 + MONTHS[every];
  const lastDay = new Date(Date.UTC(year, target + 1, 0)).getUTCDate();
  const next = new Date(Date.UTC(year, target, Math.min(day, lastDay)));
  return addDays(next.toISOString().slice(0, 10), -1);
}

/** Due dates must fall 1 to 90 days after the period they ask about. */
export function dueDateProblem(
  start: string,
  every: Every,
  dueDate: string,
): string | undefined {
  const end = periodEnd(start, every);
  if (dueDate > end && dueDate <= addDays(end, MAX_DUE_AFTER_PERIOD))
    return undefined;
  return `Choose a date 1 to ${MAX_DUE_AFTER_PERIOD} days after ${formatDay(end)}, when the period ends.`;
}

/** When the next request goes out. Its day passes while it waits for a working hour, the daily
 * email limits or a free place in the plan. */
export function nextSendText(nextSendOn: string, today: string): string {
  return nextSendOn < today
    ? "As soon as it can be sent"
    : formatDay(nextSendOn);
}
