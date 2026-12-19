import type { Metadata } from "next";

import { Outbox } from "@/components/outbox/Outbox";

export const metadata: Metadata = { title: "Outbox · ClientFlow" };

export default function OutboxPage() {
  return <Outbox />;
}
