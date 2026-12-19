"use client";

import { useListOutboxQuery, type EmailOut } from "@/lib/api/generated";

import { EmailRow } from "./EmailRow";

/** One page of emails. */
export function OutboxRows({
  cursor,
  status,
  timeZone,
  onOpen,
}: {
  cursor: string | null;
  status: EmailOut["status"] | null;
  timeZone?: string;
  onOpen: (email: EmailOut) => void;
}) {
  const { data } = useListOutboxQuery({ cursor, status });

  return data?.items.map((email) => (
    <EmailRow
      key={email.id}
      email={email}
      timeZone={timeZone}
      linkRequest
      onOpen={onOpen}
    />
  ));
}
