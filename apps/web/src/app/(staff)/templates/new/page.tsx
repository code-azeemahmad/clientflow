import type { Metadata } from "next";

import { TemplateEditor } from "@/components/templates/TemplateEditor";

export const metadata: Metadata = { title: "New template · ClientFlow" };

export default function NewTemplatePage() {
  return <TemplateEditor />;
}
