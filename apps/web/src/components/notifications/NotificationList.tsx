"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/Card";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { PageHeading } from "@/components/ui/PageHeading";
import {
  useListNotificationsQuery,
  useMarkReadMutation,
} from "@/lib/api/generated";
import { useUnreadCountQuery } from "@/lib/api/unreadCount";
import { errorMessage } from "@/lib/forms";

import { NotificationRows } from "./NotificationRows";

const POLL_MS = 30_000; // as the bell, so the list keeps up with its count

/** Every notification of the signed-in member, newest first. */
export function NotificationList() {
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const { data: unread = 0 } = useUnreadCountQuery(undefined);
  const [markRead, marking] = useMarkReadMutation();
  // The last page tells whether there is more (RTK Query shares it with NotificationRows).
  const last = useListNotificationsQuery(
    { unread: unreadOnly, cursor: cursors.at(-1) ?? null },
    {
      refetchOnMountOrArgChange: true,
      pollingInterval: cursors.length === 1 ? POLL_MS : 0,
      skipPollingIfUnfocused: true,
    },
  );
  const nextCursor = last.data?.next_cursor ?? null;
  // Reading one takes it out of the unread list, so the later pages' cursors no longer fit.
  const onRead = () => {
    if (unreadOnly) setCursors([null]);
  };
  const error = last.error ?? marking.error;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <PageHeading>Notifications</PageHeading>
        <Button
          variant="secondary"
          disabled={unread === 0}
          loading={marking.isLoading}
          onClick={() => void markRead({ markRead: { all: true } })}
        >
          Mark all as read
        </Button>
      </div>
      <CheckboxField
        label="Unread only"
        checked={unreadOnly}
        onChange={(event) => {
          setUnreadOnly(event.target.checked);
          setCursors([null]);
        }}
      />
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {last.isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {last.data && cursors.length === 1 && last.data.items.length === 0 ? (
        <EmptyState>
          {unreadOnly
            ? "Nothing unread."
            : "Nothing yet. You'll hear here when a client sends a file."}
        </EmptyState>
      ) : (
        <ul className="divide-y divide-border rounded-card border border-border bg-surface text-sm shadow-card">
          {cursors.map((cursor) => (
            <NotificationRows
              key={cursor ?? "first"}
              cursor={cursor}
              unreadOnly={unreadOnly}
              onRead={onRead}
            />
          ))}
        </ul>
      )}
      {nextCursor ? (
        <div>
          <Button
            variant="secondary"
            loading={last.isFetching}
            onClick={() => setCursors((current) => [...current, nextCursor])}
          >
            Load more
          </Button>
        </div>
      ) : null}
    </div>
  );
}
