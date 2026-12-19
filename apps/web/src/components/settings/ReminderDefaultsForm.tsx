"use client";

import { useState } from "react";
import { FormProvider, useForm } from "react-hook-form";
import { z } from "zod";

import { ReminderFields } from "@/components/reminders/ReminderFields";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import {
  useUpdateFirmSettingsMutation,
  type FirmSettings,
} from "@/lib/api/generated";
import { errorMessage, zodResolver } from "@/lib/forms";
import {
  remindersSchema,
  toReminderValues,
  toRemindersBody,
} from "@/lib/requests/reminders";

const schema = z.object({ reminders: remindersSchema });
type Values = z.infer<typeof schema>;

const toValues = (settings: FirmSettings): Values => ({
  reminders: toReminderValues(settings.reminder_defaults),
});

/** What new requests start from. Staff see it read-only. */
export function ReminderDefaultsForm({
  settings,
  canEdit,
}: {
  settings: FirmSettings;
  canEdit: boolean;
}) {
  const [update] = useUpdateFirmSettingsMutation();
  const [result, setResult] = useState<{
    tone: "success" | "danger";
    text: string;
  }>();
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: toValues(settings),
  });
  const { isSubmitting, isDirty } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setResult(undefined);
    try {
      const saved = await update({
        firmSettingsUpdate: {
          reminder_defaults: toRemindersBody(values.reminders),
        },
      }).unwrap();
      form.reset(toValues(saved));
      setResult({ tone: "success", text: "Reminder settings saved." });
    } catch (error) {
      setResult({ tone: "danger", text: errorMessage(error) });
    }
  });

  return (
    <FormProvider {...form}>
      <form
        onSubmit={onSubmit}
        noValidate
        className="flex max-w-xl flex-col gap-4"
      >
        {canEdit ? null : (
          <Alert tone="info">Only owners can change these settings.</Alert>
        )}
        {result ? <Alert tone={result.tone}>{result.text}</Alert> : null}
        <p className="text-sm text-muted">
          New requests start from these settings. Requests you already created
          keep their own.
        </p>
        <fieldset disabled={!canEdit}>
          <legend className="sr-only">Reminder defaults</legend>
          <ReminderFields />
        </fieldset>
        {canEdit ? (
          <div>
            <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
              Save changes
            </Button>
          </div>
        ) : null}
      </form>
    </FormProvider>
  );
}
