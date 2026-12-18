"use client";

import { useFormContext } from "react-hook-form";

import { CheckboxField } from "@/components/ui/CheckboxField";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useListMembersQuery } from "@/lib/api/generated";
import { addDays } from "@/lib/format";
import { memberOptions } from "@/lib/members";
import type { WizardValues } from "@/lib/requests/wizard";
import { MAX_DUE_YEARS } from "@/lib/requests/schemas";
import { MAX_TITLE } from "@/lib/templates/schemas";

const DAYS_PER_YEAR = 365;

/** Title, due date (firm's today or later), optional period, assignee and reminders. */
export function DetailsStep({ today }: { today: string }) {
  const { register, watch, formState } = useFormContext<WizardValues>();
  const members = useListMembersQuery();
  const remindersOn = watch("reminders_enabled");
  const errors = formState.errors;
  return (
    <fieldset className="flex flex-col gap-4">
      <legend className="mb-2 text-lg font-semibold">
        Dates and reminders
      </legend>
      <TextField
        label="Title"
        hint="The client sees this, e.g. “Q1 2026 bookkeeping”."
        maxLength={MAX_TITLE}
        error={errors.title?.message}
        {...register("title")}
      />
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField
          label="Due date"
          type="date"
          min={today}
          max={addDays(today, MAX_DUE_YEARS * DAYS_PER_YEAR)}
          error={errors.due_date?.message}
          {...register("due_date")}
        />
        <TextField
          label="Period start (optional)"
          type="date"
          error={errors.period_start?.message}
          {...register("period_start")}
        />
        <TextField
          label="Period end (optional)"
          type="date"
          error={errors.period_end?.message}
          {...register("period_end")}
        />
      </div>
      <div className="max-w-sm">
        <SelectField
          label="Assigned to"
          options={memberOptions(members.data?.items ?? [])}
          error={errors.assigned_user_id?.message}
          {...register("assigned_user_id")}
        />
      </div>
      <div className="flex flex-wrap items-end gap-4">
        <CheckboxField
          label="Send reminders"
          {...register("reminders_enabled")}
        />
        {remindersOn ? (
          <div className="w-40">
            <TextField
              label="Every (days)"
              type="number"
              min={1}
              max={30}
              error={errors.interval_days?.message}
              {...register("interval_days", { valueAsNumber: true })}
            />
          </div>
        ) : null}
      </div>
      <p className="text-xs text-muted">
        Reminders start once the request is sent. Recurring requests arrive in a
        later release.
      </p>
    </fieldset>
  );
}
