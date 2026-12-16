"use client";

import Link from "next/link";

import { useListClientsQuery } from "@/lib/api/generated";

const EMAIL_PROBLEM = {
  bounced: "bounced",
  unsubscribed: "unsubscribed",
} as const;

/** One page of the client table (each "Load more" adds another page). */
export function ClientRows({
  q,
  archived,
  cursor,
}: {
  q: string;
  archived: boolean;
  cursor: string | null;
}) {
  const { data, isLoading } = useListClientsQuery({
    q: q || null,
    archived,
    cursor,
  });
  if (isLoading && cursor === null) {
    return (
      <tr>
        <td colSpan={3} className="px-4 py-3 text-muted">
          Loading…
        </td>
      </tr>
    );
  }
  return (
    <>
      {data?.items.map((client) => (
        <tr key={client.id} className="border-b border-border last:border-0">
          <td className="px-4 py-2">
            <Link
              href={`/clients/${client.id}`}
              className="font-medium text-brand hover:underline"
            >
              {client.display_name}
            </Link>
          </td>
          <td className="px-4 py-2 text-muted">
            {client.email}
            {client.email_status === "ok" ? null : (
              <span className="ml-2 text-xs text-danger">
                (email {EMAIL_PROBLEM[client.email_status]})
              </span>
            )}
          </td>
          <td className="px-4 py-2 text-right tabular-nums">
            {client.open_requests}
          </td>
        </tr>
      ))}
    </>
  );
}
