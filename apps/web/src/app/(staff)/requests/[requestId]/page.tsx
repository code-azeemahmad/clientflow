import type { Metadata } from "next";

import { RequestDetailView } from "@/components/requests/RequestDetailView";
import { NotFound } from "@/components/staff/NotFound";
import { isUuid } from "@/lib/ids";

export const metadata: Metadata = { title: "Request · ClientFlow" };

export default async function RequestPage({
  params,
}: PageProps<"/requests/[requestId]">) {
  const { requestId } = await params;
  if (!isUuid(requestId)) return <NotFound what="request" back="/dashboard" />;
  return <RequestDetailView requestId={requestId} />;
}
