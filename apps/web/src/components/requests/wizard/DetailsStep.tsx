"use client";

import { useFormContext } from "react-hook-form";

import { ReminderFields } from "@/components/reminders/ReminderFields";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useListMembersQuery } from "@/lib/api/generated";
import { addDays, formatDay } from "@/lib/format";
import { memberOptions } from "@/lib/members";
import { periodEnd } from "@/lib/requests/recurrence";
import type { WizardValues } from "@/lib/requests/wizard";
import { MAX_DUE_YEARS } from "@/lib/requests/schemas";
import { MAX_TITLE, RECURRENCES } from "@/lib/templates/schemas";

const DAYS_PER_YEAR = 365;

/** Title, due date (firm's today or later), period, recurrence, assignee and reminders. */
export function DetailsStep({ today }: { today: string }) {
  const { register, watch, formState } = useFormContext<WizardValues>();
  const members = useListMembersQuery();
  const recurrence = watch("recurrence");
  const start = watch("period_start");
  const repeats = recurrence !== "none";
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
      <div className="max-w-sm">
        <SelectField
          label="Repeats"
          options={RECURRENCES}
          {...register("recurrence")}
        />
      </div>
      {repeats ? (
        <p className="text-sm text-muted">
          {start
            ? `The first period ends on ${formatDay(periodEnd(start, recurrence))}.`
            : "Each request asks for one period."}{" "}
          The next requests are created and emailed by themselves, a few days
          before each period ends, until you stop them. The period is added to
          the title.
        </p>
      ) : null}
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
          label={repeats ? "First period starts" : "Period start (optional)"}
          type="date"
          error={errors.period_start?.message}
          {...register("period_start")}
        />
        {repeats ? null : (
          <TextField
            label="Period end (optional)"
            type="date"
            error={errors.period_end?.message}
            {...register("period_end")}
          />
        )}
      </div>
      <div className="max-w-sm">
        <SelectField
          label="Assigned to"
          options={memberOptions(members.data?.items ?? [])}
          error={errors.assigned_user_id?.message}
          {...register("assigned_user_id")}
        />
      </div>
      <ReminderFields />
    </fieldset>
  );
}
