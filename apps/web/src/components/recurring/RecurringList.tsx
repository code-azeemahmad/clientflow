"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { EmptyState } from "@/components/ui/Card";
import { InlineConfirm } from "@/components/ui/InlineConfirm";
import { PageHeading } from "@/components/ui/PageHeading";
import {
  useListRecurringQuery,
  useMeQuery,
  useStopRecurrenceMutation,
  type RecurringRequest,
} from "@/lib/api/generated";
import { todayIn } from "@/lib/format";
import { errorMessage } from "@/lib/forms";
import { EVERY_LABEL, nextSendText } from "@/lib/requests/recurrence";

/** Every request that repeats until stopped, the next to go out first. */
export function RecurringList() {
  const { data, error, isLoading } = useListRecurringQuery(undefined, {
    refetchOnMountOrArgChange: true,
  });
  const { data: me } = useMeQuery();
  const today = me ? todayIn(me.firm.timezone) : "";
  const [stopped, setStopped] = useState<string>();
  const notice = useRef<HTMLDivElement>(null);

  // The stopped row goes away, and the focused button with it.
  useEffect(() => {
    if (stopped) notice.current?.focus();
  }, [stopped]);

  return (
    <div className="flex flex-col gap-6">
      <PageHeading>Recurring requests</PageHeading>
      <p className="text-sm text-muted">
        These are created and emailed to the client by themselves, as each
        period ends. Set one up when you create a request.
      </p>
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {stopped ? (
        <div ref={notice} tabIndex={-1} className="focus:outline-none">
          <Alert tone="success">{stopped} no longer repeats.</Alert>
        </div>
      ) : null}
      {isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {data?.items.length === 0 ? (
        <EmptyState>Nothing repeats yet.</EmptyState>
      ) : null}
      {data?.items.length ? (
        <ul className="divide-y divide-border rounded-card border border-border bg-surface text-sm shadow-card">
          {data.items.map((item) => (
            <RecurringRow
              key={item.request_id}
              item={item}
              today={today}
              onStopped={() => setStopped(item.title)}
            />
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function RecurringRow({
  item,
  today,
  onStopped,
}: {
  item: RecurringRequest;
  today: string;
  onStopped: () => void;
}) {
  const [stop, { isLoading, error }] = useStopRecurrenceMutation();

  async function stopIt() {
    const { data } = await stop({ requestId: item.request_id });
    if (data) onStopped();
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 p-3">
      <div className="flex min-w-0 flex-col gap-1">
        <Link
          href={`/requests/${item.request_id}`}
          className="font-medium break-words text-brand hover:underline"
        >
          {item.title}
        </Link>
        <p className="text-xs break-words text-muted">
          <Link href={`/clients/${item.client.id}`} className="hover:underline">
            {item.client.display_name}
          </Link>{" "}
          · {EVERY_LABEL[item.every]} · Next:{" "}
          {nextSendText(item.next_send_on, today)}
        </p>
        {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      </div>
      <InlineConfirm
        trigger="Stop"
        triggerLabel={`Stop: ${item.title}`}
        question={`Stop repeating ${item.title}?`}
        confirm="Stop repeating"
        keep="Keep repeating"
        busy={isLoading}
        onConfirm={() => void stopIt()}
      />
    </li>
  );
}
