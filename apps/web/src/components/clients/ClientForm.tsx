"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { TextField } from "@/components/ui/TextField";
import {
  CLIENT_FIELDS,
  MAX_NAME,
  MAX_NOTES,
  clientSchema,
  type ClientValues,
} from "@/lib/clients/schemas";
import { applyServerErrors, zodResolver } from "@/lib/forms";

const EMPTY: ClientValues = {
  display_name: "",
  email: "",
  phone: "",
  external_ref: "",
  notes: "",
};

/** Add or edit a client. `onSave` rejects with the API error, shown on the fields. */
export function ClientForm({
  initial = EMPTY,
  submitLabel,
  onSave,
  onCancel,
}: {
  initial?: ClientValues;
  submitLabel: string;
  onSave: (values: ClientValues) => Promise<void>;
  onCancel: () => void;
}) {
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<ClientValues>({
    resolver: zodResolver(clientSchema),
    defaultValues: initial,
  });

  async function submit(values: ClientValues) {
    setFormError(undefined);
    try {
      await onSave(values);
    } catch (error) {
      setFormError(applyServerErrors(error, setError, CLIENT_FIELDS));
    }
  }

  return (
    <form
      noValidate
      onSubmit={handleSubmit(submit)}
      className="flex flex-col gap-4"
    >
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <div className="grid gap-4 sm:grid-cols-2">
        <TextField
          label="Name"
          autoComplete="off"
          maxLength={MAX_NAME}
          error={errors.display_name?.message}
          {...register("display_name")}
        />
        <TextField
          label="Email"
          type="email"
          autoComplete="off"
          hint="Requests and reminders go here."
          error={errors.email?.message}
          {...register("email")}
        />
        <TextField
          label="Phone (optional)"
          type="tel"
          autoComplete="off"
          error={errors.phone?.message}
          {...register("phone")}
        />
        <TextField
          label="Your reference (optional)"
          autoComplete="off"
          error={errors.external_ref?.message}
          {...register("external_ref")}
        />
      </div>
      <TextAreaField
        label="Notes (optional)"
        hint="Only your practice sees these."
        maxLength={MAX_NOTES}
        error={errors.notes?.message}
        {...register("notes")}
      />
      <div className="flex gap-2">
        <Button type="submit" loading={isSubmitting}>
          {submitLabel}
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
