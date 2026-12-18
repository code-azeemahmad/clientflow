import type { Metadata } from "next";

import { ClientList } from "@/components/clients/ClientList";

export const metadata: Metadata = { title: "Clients · ClientFlow" };

export default function ClientsPage() {
  return <ClientList />;
}
