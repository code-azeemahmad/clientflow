"use client";

import { useState } from "react";
import { FormProvider, useForm } from "react-hook-form";

import { ReminderFields } from "@/components/reminders/ReminderFields";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import {
  useUpdateRequestMutation,
  type Member,
  type RequestOut,
} from "@/lib/api/generated";
import { applyServerErrors, zodResolver } from "@/lib/forms";
import { memberOptions } from "@/lib/members";
import {
  sameReminders,
  toReminderValues,
  toRemindersBody,
} from "@/lib/requests/reminders";
import {
  REQUEST_EDIT_FIELDS,
  requestEditSchema,
  type RequestEditValues,
} from "@/lib/requests/schemas";
import { MAX_TITLE } from "@/lib/templates/schemas";

/** Title, due date, assignee and reminders. Sends only what changed. */
export function RequestEditForm({
  request,
  members,
  onDone,
}: {
  request: RequestOut;
  members: readonly Member[];
  onDone: () => void;
}) {
  const [update] = useUpdateRequestMutation();
  const [formError, setFormError] = useState<string>();
  const initial: RequestEditValues = {
    title: request.title,
    due_date: request.due_date,
    assigned_user_id: request.assigned_user_id ?? "",
    reminders: toReminderValues(request.reminders),
  };
  const form = useForm<RequestEditValues>({
    resolver: zodResolver(requestEditSchema),
    defaultValues: initial,
  });
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = form;

  async function save(values: RequestEditValues) {
    setFormError(undefined);
    const assignee = values.assigned_user_id || null;
    const changes = {
      ...(values.title !== initial.title ? { title: values.title } : {}),
      ...(values.due_date !== initial.due_date
        ? { due_date: values.due_date }
        : {}),
      ...(assignee !== request.assigned_user_id
        ? { assigned_user_id: assignee }
        : {}),
      ...(sameReminders(values.reminders, initial.reminders)
        ? {}
        : { reminders: toRemindersBody(values.reminders) }),
    };
    if (Object.keys(changes).length === 0) {
      onDone();
      return;
    }
    try {
      await update({ requestId: request.id, requestUpdate: changes }).unwrap();
      onDone();
    } catch (error) {
      setFormError(applyServerErrors(error, setError, REQUEST_EDIT_FIELDS));
    }
  }

  return (
    <FormProvider {...form}>
      <form
        noValidate
        onSubmit={handleSubmit(save)}
        className="flex flex-col gap-4"
      >
        {formError ? <Alert tone="danger">{formError}</Alert> : null}
        <TextField
          label="Title"
          maxLength={MAX_TITLE}
          error={errors.title?.message}
          {...register("title")}
        />
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            label="Due date"
            type="date"
            error={errors.due_date?.message}
            {...register("due_date")}
          />
          <SelectField
            label="Assigned to"
            options={memberOptions(members)}
            error={errors.assigned_user_id?.message}
            {...register("assigned_user_id")}
          />
        </div>
        <ReminderFields />
        <div className="flex gap-2">
          <Button type="submit" loading={isSubmitting}>
            Save
          </Button>
          <Button variant="secondary" onClick={onDone}>
            Cancel
          </Button>
        </div>
      </form>
    </FormProvider>
  );
}
