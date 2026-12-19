"use client";

import { useState } from "react";

import { EmailPreview } from "@/components/outbox/EmailPreview";
import { EmailRow } from "@/components/outbox/EmailRow";
import { useMeQuery, type EmailOut } from "@/lib/api/generated";

/** What the client was sent about this request, newest first. */
export function EmailTimeline({ emails }: { emails: readonly EmailOut[] }) {
  const [open, setOpen] = useState<EmailOut>();
  const { data: me } = useMeQuery();
  return (
    <section aria-labelledby="emails-heading" className="flex flex-col gap-3">
      <h2 id="emails-heading" className="text-lg font-semibold">
        Emails to the client
      </h2>
      {emails.length ? (
        <ol className="divide-y divide-border rounded-card border border-border bg-surface text-sm shadow-card">
          {emails.map((email) => (
            <EmailRow
              key={email.id}
              email={email}
              timeZone={me?.firm.timezone}
              onOpen={setOpen}
            />
          ))}
        </ol>
      ) : (
        <p className="text-sm text-muted">No emails yet.</p>
      )}
      {open ? (
        <EmailPreview email={open} onClose={() => setOpen(undefined)} />
      ) : null}
    </section>
  );
}
