"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { ConfirmAction } from "@/components/ui/ConfirmAction";
import {
  useArchiveTemplateMutation,
  type TemplateOut,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

export function ArchiveTemplate({ template }: { template: TemplateOut }) {
  const router = useRouter();
  const [archive, { isLoading }] = useArchiveTemplateMutation();
  const [error, setError] = useState<string>();

  async function run() {
    setError(undefined);
    try {
      await archive({ templateId: template.id }).unwrap();
      router.push("/templates");
    } catch (archiveError) {
      setError(errorMessage(archiveError));
    }
  }

  return (
    <ConfirmAction
      id="archive-template"
      title="Archive template"
      description="New requests can no longer use it. Requests made from it keep their checklist. Its name stays taken."
      trigger="Archive template"
      question={`Archive ${template.name}?`}
      confirm="Archive"
      busy={isLoading}
      error={error}
      onConfirm={() => void run()}
    />
  );
}
