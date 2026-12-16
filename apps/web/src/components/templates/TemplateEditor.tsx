"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { FormProvider, useForm, useWatch } from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import { SelectField } from "@/components/ui/SelectField";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { TextField } from "@/components/ui/TextField";
import {
  useCreateTemplateMutation,
  useReplaceTemplateMutation,
  type TemplateOut,
} from "@/lib/api/generated";
import { applyServerErrors, errorMessage, zodResolver } from "@/lib/forms";
import {
  MAX_ITEMS,
  MAX_NAME,
  MAX_TEXT,
  RECURRENCES,
  templateFields,
  templateSchema,
  templateValues,
  toTemplateBody,
  type TemplateValues,
} from "@/lib/templates/schemas";

import { ArchiveTemplate } from "./ArchiveTemplate";
import { ChecklistItemsEditor } from "./ChecklistItemsEditor";
import { useDocTypeOptions } from "./useDocTypeOptions";

/**
 * Create a template or replace one (the API swaps the whole checklist in one PUT, so this
 * always sends every item). Requests already created keep their own copy of the items.
 */
export function TemplateEditor({ template }: { template?: TemplateOut }) {
  const router = useRouter();
  const docTypes = useDocTypeOptions();
  const [create] = useCreateTemplateMutation();
  const [replace] = useReplaceTemplateMutation();
  const [result, setResult] = useState<{
    tone: "success" | "danger";
    text: string;
  }>();
  const readOnly = template?.is_archived ?? false;
  const form = useForm<TemplateValues>({
    resolver: zodResolver(templateSchema),
    defaultValues: templateValues(template),
  });
  const itemCount = useWatch({ control: form.control, name: "items" }).length;
  const { errors, isSubmitting } = form.formState;

  async function save(values: TemplateValues) {
    setResult(undefined);
    try {
      const templateIn = toTemplateBody(values);
      if (!template) {
        const created = await create({ templateIn }).unwrap();
        router.push(`/templates/${created.id}`);
        return;
      }
      const saved = await replace({
        templateId: template.id,
        templateIn,
      }).unwrap();
      form.reset(templateValues(saved));
      setResult({ tone: "success", text: "Template saved." });
    } catch (error) {
      const fields = templateFields(values.items.length);
      const text = applyServerErrors(error, form.setError, fields);
      if (text) setResult({ tone: "danger", text });
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <Link href="/templates" className="text-sm text-muted hover:underline">
          Templates
        </Link>
        <PageHeading>{template ? template.name : "New template"}</PageHeading>
      </div>
      {readOnly ? (
        <Alert tone="info">
          This template is archived: it can be read but not changed.
        </Alert>
      ) : null}
      {docTypes.error ? (
        <Alert tone="danger">{errorMessage(docTypes.error)}</Alert>
      ) : null}
      {result ? <Alert tone={result.tone}>{result.text}</Alert> : null}

      <FormProvider {...form}>
        <form
          noValidate
          onSubmit={form.handleSubmit(save)}
          className="flex flex-col gap-6"
        >
          <fieldset disabled={readOnly} className="flex flex-col gap-6">
            <Card className="flex flex-col gap-4">
              <div className="grid gap-4 md:grid-cols-[2fr_1fr]">
                <TextField
                  label="Name"
                  maxLength={MAX_NAME}
                  error={errors.name?.message}
                  {...form.register("name")}
                />
                <SelectField
                  label="Usually sent"
                  options={RECURRENCES}
                  error={errors.default_recurrence?.message}
                  {...form.register("default_recurrence")}
                />
              </div>
              <TextAreaField
                label="Description (optional)"
                rows={2}
                maxLength={MAX_TEXT}
                error={errors.description?.message}
                {...form.register("description")}
              />
            </Card>
            <section
              aria-labelledby="items-heading"
              className="flex flex-col gap-3"
            >
              <h2 id="items-heading" className="text-lg font-semibold">
                Checklist ({itemCount} of at most {MAX_ITEMS})
              </h2>
              <ChecklistItemsEditor />
            </section>
          </fieldset>
          {readOnly ? null : (
            <div className="flex gap-2">
              <Button
                type="submit"
                loading={isSubmitting}
                disabled={docTypes.isLoading}
              >
                {template ? "Save template" : "Create template"}
              </Button>
              <Link
                href="/templates"
                className="inline-flex min-h-10 items-center rounded-control px-4 text-sm font-medium hover:bg-canvas"
              >
                Cancel
              </Link>
            </div>
          )}
        </form>
      </FormProvider>

      {template && !readOnly ? <ArchiveTemplate template={template} /> : null}
    </div>
  );
}
