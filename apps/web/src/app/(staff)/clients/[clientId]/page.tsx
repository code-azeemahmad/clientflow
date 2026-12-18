import type { Metadata } from "next";

import { ClientWorkspace } from "@/components/clients/ClientWorkspace";
import { NotFound } from "@/components/staff/NotFound";
import { isUuid } from "@/lib/ids";

export const metadata: Metadata = { title: "Client · ClientFlow" };

export default async function ClientPage({
  params,
}: PageProps<"/clients/[clientId]">) {
  const { clientId } = await params;
  if (!isUuid(clientId)) return <NotFound what="client" back="/clients" />;
  return <ClientWorkspace clientId={clientId} />;
}
