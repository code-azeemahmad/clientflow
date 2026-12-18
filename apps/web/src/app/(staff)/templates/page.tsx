import type { Metadata } from "next";

import { TemplateList } from "@/components/templates/TemplateList";

export const metadata: Metadata = { title: "Templates · ClientFlow" };

export default function TemplatesPage() {
  return <TemplateList />;
}
