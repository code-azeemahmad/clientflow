"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { EmptyState } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import { SelectField } from "@/components/ui/SelectField";
import {
  useListOutboxQuery,
  useMeQuery,
  type EmailOut,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";
import { EMAIL_STATUS } from "@/lib/status";

import { EmailPreview } from "./EmailPreview";
import { OutboxRows } from "./OutboxRows";

const FILTERS = (["queued", "sent", "failed", "suppressed"] as const).map(
  (value) => ({ value, label: EMAIL_STATUS[value].label }),
);

/** Every email to the firm's clients, newest first, with what each one said. */
export function Outbox() {
  const [status, setStatus] = useState<EmailOut["status"] | null>(null);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [open, setOpen] = useState<EmailOut>();
  const { data: me } = useMeQuery();
  // The last page tells whether there is more (RTK Query shares it with OutboxRows).
  const last = useListOutboxQuery(
    { cursor: cursors.at(-1) ?? null, status },
    { refetchOnMountOrArgChange: true },
  );
  const nextCursor = last.data?.next_cursor ?? null;

  return (
    <div className="flex flex-col gap-6">
      <PageHeading>Outbox</PageHeading>
      {me?.is_demo ? (
        <Alert tone="info">
          Demo practices send no email. These are the emails your clients would
          get.
        </Alert>
      ) : null}
      <div className="max-w-xs">
        <SelectField
          label="Status"
          value={status ?? ""}
          options={[{ value: "", label: "All" }, ...FILTERS]}
          onChange={(event) => {
            const chosen = FILTERS.find((f) => f.value === event.target.value);
            setStatus(chosen?.value ?? null);
            setCursors([null]);
          }}
        />
      </div>
      {last.error ? (
        <Alert tone="danger">{errorMessage(last.error)}</Alert>
      ) : null}
      {last.isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {last.data && cursors.length === 1 && last.data.items.length === 0 ? (
        <EmptyState>
          {status
            ? "No emails with this status."
            : "No emails yet. Send a request and its email shows here."}
        </EmptyState>
      ) : (
        <ul className="divide-y divide-border rounded-card border border-border bg-surface text-sm shadow-card">
          {cursors.map((cursor) => (
            <OutboxRows
              key={cursor ?? "first"}
              cursor={cursor}
              status={status}
              timeZone={me?.firm.timezone}
              onOpen={setOpen}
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
      {open ? (
        <EmailPreview email={open} onClose={() => setOpen(undefined)} />
      ) : null}
    </div>
  );
}
