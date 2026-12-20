"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import {
  useUpdateFirmSettingsMutation,
  type FirmSettings,
  type FirmSettingsUpdate,
} from "@/lib/api/generated";
import { applyServerErrors, zodResolver } from "@/lib/forms";
import { timeZones } from "@/lib/format";
import {
  MAX_RETENTION,
  MAX_THRESHOLD,
  MIN_RETENTION,
  MIN_THRESHOLD,
  firmSettingsSchema,
  type FirmSettingsValues,
} from "@/lib/settings/schemas";

const FIELDS = [
  "name",
  "timezone",
  "ai_enabled",
  "ai_confidence_threshold",
  "retention_months",
] as const;

function toValues(settings: FirmSettings): FirmSettingsValues {
  return {
    name: settings.name,
    timezone: settings.timezone,
    ai_enabled: settings.ai_enabled,
    ai_confidence_threshold: Number(settings.ai_confidence_threshold),
    retention_months: settings.retention_months,
  };
}

/** Sends only the fields that changed (PATCH keeps the rest). Staff see it read-only. */
export function FirmSettingsForm({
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
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting, dirtyFields, isDirty },
  } = useForm<FirmSettingsValues>({
    resolver: zodResolver(firmSettingsSchema),
    defaultValues: toValues(settings),
  });

  const onSubmit = handleSubmit(async (values) => {
    setResult(undefined);
    const changes: FirmSettingsUpdate = {};
    if (dirtyFields.name) changes.name = values.name;
    if (dirtyFields.timezone) changes.timezone = values.timezone;
    if (dirtyFields.ai_enabled) changes.ai_enabled = values.ai_enabled;
    if (dirtyFields.ai_confidence_threshold) {
      changes.ai_confidence_threshold =
        values.ai_confidence_threshold.toFixed(2);
    }
    if (dirtyFields.retention_months)
      changes.retention_months = values.retention_months;
    try {
      const saved = await update({ firmSettingsUpdate: changes }).unwrap();
      reset(toValues(saved));
      setResult({ tone: "success", text: "Settings saved." });
    } catch (error) {
      const message = applyServerErrors(error, setError, FIELDS);
      if (message) setResult({ tone: "danger", text: message });
    }
  });

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="flex max-w-xl flex-col gap-4"
    >
      {canEdit ? null : (
        <Alert tone="info">Only owners can change these settings.</Alert>
      )}
      {result ? <Alert tone={result.tone}>{result.text}</Alert> : null}
      <fieldset disabled={!canEdit} className="flex flex-col gap-4">
        <legend className="sr-only">Practice settings</legend>
        <TextField
          label="Practice name"
          error={errors.name?.message}
          {...register("name")}
        />
        <SelectField
          label="Time zone"
          options={timeZones(settings.timezone).map((zone) => ({
            value: zone,
            label: zone,
          }))}
          error={errors.timezone?.message}
          {...register("timezone")}
        />
        <div className="flex items-start gap-2 text-sm">
          <input
            id="ai_enabled"
            type="checkbox"
            className="mt-1 size-4 accent-brand"
            aria-describedby="ai_enabled-hint"
            {...register("ai_enabled")}
          />
          <div>
            <label htmlFor="ai_enabled" className="font-medium">
              Check uploads with AI
            </label>
            <p id="ai_enabled-hint" className="text-xs text-muted">
              Flags files that don&apos;t look like what was asked for. You
              always make the final call. Files are sent to Google Gemini, which
              may use them to improve its products: made-up documents only.
            </p>
          </div>
        </div>
        <TextField
          label="AI confidence threshold"
          type="number"
          inputMode="decimal"
          step="0.01"
          min={MIN_THRESHOLD}
          max={MAX_THRESHOLD}
          hint={`Between ${MIN_THRESHOLD.toFixed(2)} and ${MAX_THRESHOLD}. Lower flags fewer files.`}
          error={errors.ai_confidence_threshold?.message}
          {...register("ai_confidence_threshold", { valueAsNumber: true })}
        />
        <TextField
          label="Keep files for (months)"
          type="number"
          inputMode="numeric"
          step="1"
          min={MIN_RETENTION}
          max={MAX_RETENTION}
          hint={`Between ${MIN_RETENTION} and ${MAX_RETENTION} months, then files are deleted.`}
          error={errors.retention_months?.message}
          {...register("retention_months", { valueAsNumber: true })}
        />
      </fieldset>
      {canEdit ? (
        <div>
          <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
            Save changes
          </Button>
        </div>
      ) : null}
    </form>
  );
}
