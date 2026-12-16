"use client";

import Link from "next/link";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { EmptyState } from "@/components/ui/Card";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { PageHeading } from "@/components/ui/PageHeading";
import { useListTemplatesQuery } from "@/lib/api/generated";
import { formatDate } from "@/lib/format";
import { errorMessage } from "@/lib/forms";
import { RECURRENCES } from "@/lib/templates/schemas";

const RECURRENCE_LABEL = Object.fromEntries(
  RECURRENCES.map((option) => [option.value, option.label]),
);

/** The practice's checklists; archived ones on request. */
export function TemplateList() {
  const [archived, setArchived] = useState(false);
  const { data, error, isLoading } = useListTemplatesQuery({ archived });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageHeading>Templates</PageHeading>
        <Link
          href="/templates/new"
          className="inline-flex min-h-10 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand/90"
        >
          New template
        </Link>
      </div>
      <CheckboxField
        label="Show archived templates"
        checked={archived}
        onChange={(event) => setArchived(event.target.checked)}
      />
      {isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {data && data.items.length === 0 ? (
        <EmptyState>
          {archived ? "No archived templates." : "No templates yet."}
        </EmptyState>
      ) : null}
      {data && data.items.length > 0 ? (
        <ul className="grid gap-3 md:grid-cols-2">
          {data.items.map((template) => (
            <li key={template.id}>
              <Link
                href={`/templates/${template.id}`}
                className="flex h-full flex-col gap-1 rounded-card border border-border bg-surface p-4 shadow-card transition-colors hover:border-brand focus-visible:border-brand"
              >
                <span className="font-medium text-brand">{template.name}</span>
                {template.description ? (
                  <span className="line-clamp-2 text-sm text-muted">
                    {template.description}
                  </span>
                ) : null}
                <span className="mt-auto pt-2 text-xs text-muted">
                  {template.item_count} items ·{" "}
                  {RECURRENCE_LABEL[template.default_recurrence]} · updated{" "}
                  {formatDate(template.updated_at)}
                  {template.is_archived ? " · archived" : ""}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
