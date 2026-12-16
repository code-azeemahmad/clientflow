"use client";

import { NotFound } from "@/components/staff/NotFound";
import { Alert } from "@/components/ui/Alert";
import { useGetTemplateQuery } from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";

import { TemplateEditor } from "./TemplateEditor";

export function TemplateDetail({ templateId }: { templateId: string }) {
  const { data, error, isLoading } = useGetTemplateQuery({ templateId });
  if (isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (statusOf(error) === 404)
    return <NotFound what="template" back="/templates" />;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;
  // Keyed by version: a refetch after saving starts the form from the stored checklist.
  return <TemplateEditor key={data.updated_at} template={data} />;
}
