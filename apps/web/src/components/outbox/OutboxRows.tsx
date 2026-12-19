"use client";

import Link from "next/link";

import { StatusPill } from "@/components/ui/StatusPill";
import { useListOutboxQuery, type EmailOut } from "@/lib/api/generated";
import { EMAIL_KIND, NOT_SENT_REASON } from "@/lib/emails";
import { formatDate } from "@/lib/format";
import { EMAIL_STATUS } from "@/lib/status";

/** One page of emails. Subjects and addresses are user input: always rendered as text. */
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
    <li key={email.id} className="flex flex-col gap-1 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => onOpen(email)}
          className="min-w-0 text-left font-medium break-words text-brand hover:underline"
        >
          {email.subject}
        </button>
        <StatusPill view={EMAIL_STATUS[email.status]} />
      </div>
      <p className="text-xs break-words text-muted">
        {EMAIL_KIND[email.kind]} · {email.to_email} ·{" "}
        <time dateTime={email.sent_at ?? email.created_at}>
          {formatDate(email.sent_at ?? email.created_at, timeZone)}
        </time>
        {email.request_id ? (
          <>
            {" · "}
            <Link
              href={`/requests/${email.request_id}`}
              className="text-brand hover:underline"
            >
              View request
            </Link>
          </>
        ) : null}
      </p>
      {email.reason ? (
        <p className="text-sm">{NOT_SENT_REASON[email.reason]}</p>
      ) : null}
    </li>
  ));
}
