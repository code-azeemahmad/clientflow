"use client";

import { useMeQuery } from "@/lib/api/generated";

import { WizardForm } from "./WizardForm";

/**
 * Client → checklist → dates and reminders → review. Creates a draft: sending (and
 * recurrence) arrive with the portal and scheduled jobs. `?client=` preselects the client.
 */
export function RequestWizard() {
  const { data: me } = useMeQuery();
  if (!me) return null; // inside the staff gate: /auth/me is already loaded
  return <WizardForm timeZone={me.firm.timezone} />;
}
