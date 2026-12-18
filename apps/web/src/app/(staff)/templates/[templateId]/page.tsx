import type { Metadata } from "next";

import { NotFound } from "@/components/staff/NotFound";
import { TemplateDetail } from "@/components/templates/TemplateDetail";
import { isUuid } from "@/lib/ids";

export const metadata: Metadata = { title: "Template · ClientFlow" };

export default async function TemplatePage({
  params,
}: PageProps<"/templates/[templateId]">) {
  const { templateId } = await params;
  if (!isUuid(templateId))
    return <NotFound what="template" back="/templates" />;
  return <TemplateDetail templateId={templateId} />;
}
