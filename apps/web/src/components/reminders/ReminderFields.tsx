"use client";

import { useFormContext } from "react-hook-form";

import { CheckboxField } from "@/components/ui/CheckboxField";
import { TextField } from "@/components/ui/TextField";
import {
  MAX_INTERVAL_DAYS,
  MAX_REMINDERS,
  type ReminderValues,
} from "@/lib/requests/reminders";

/** The `reminders` part of the surrounding form. */
export function ReminderFields() {
  const { register, watch, formState } = useFormContext<{
    reminders: ReminderValues;
  }>();
  const errors = formState.errors.reminders;
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="sr-only">Reminders</legend>
      <CheckboxField
        label="Send reminders"
        {...register("reminders.enabled")}
      />
      {watch("reminders.enabled") ? (
        <>
          <div className="grid gap-4 sm:grid-cols-3">
            <TextField
              label="Every (days)"
              type="number"
              min={1}
              max={MAX_INTERVAL_DAYS}
              error={errors?.interval_days?.message}
              {...register("reminders.interval_days", { valueAsNumber: true })}
            />
            <TextField
              label="Once overdue, every (days)"
              type="number"
              min={1}
              max={MAX_INTERVAL_DAYS}
              error={errors?.overdue_interval_days?.message}
              {...register("reminders.overdue_interval_days", {
                valueAsNumber: true,
              })}
            />
            <TextField
              label="At most (reminders)"
              type="number"
              min={0}
              max={MAX_REMINDERS}
              error={errors?.max_reminders?.message}
              {...register("reminders.max_reminders", { valueAsNumber: true })}
            />
          </div>
          <CheckboxField
            label="Also remind on the due date"
            {...register("reminders.send_on_due_date")}
          />
        </>
      ) : null}
      <p className="text-xs text-muted">
        Reminders list only what is still missing. They go out Monday to Friday,
        in the morning, and stop when everything is in.
      </p>
    </fieldset>
  );
}
