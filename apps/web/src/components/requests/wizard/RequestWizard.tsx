"use client";

import { Alert } from "@/components/ui/Alert";
import { useGetFirmSettingsQuery } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

import { WizardForm } from "./WizardForm";

/**
 * Client → checklist → dates, recurrence and reminders → review, then send or keep a draft.
 * `?client=` preselects the client; reminders start from the practice's defaults.
 */
export function RequestWizard() {
  const { data: firm, error, isLoading } = useGetFirmSettingsQuery();
  if (isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (!firm) return <Alert tone="danger">{errorMessage(error)}</Alert>;
  return (
    <WizardForm
      timeZone={firm.timezone}
      reminderDefaults={firm.reminder_defaults}
    />
  );
}
