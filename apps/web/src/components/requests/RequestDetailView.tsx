"use client";

import Link from "next/link";
import { useState } from "react";

import { useDocTypeOptions } from "@/components/templates/useDocTypeOptions";
import { NotFound } from "@/components/staff/NotFound";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  api,
  useGetRequestQuery,
  useListMembersQuery,
  useMeQuery,
} from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";
import { useItemWritePending } from "@/lib/requests/useItemWritePending";
import { isClosed, requestStatusView } from "@/lib/status";
import { useAppSelector } from "@/store";

import { AddItemForm } from "./AddItemForm";
import { CancelRequest } from "./CancelRequest";
import { ClientAccess } from "./ClientAccess";
import { EmailTimeline } from "./EmailTimeline";
import { FileRow } from "./FileRow";
import { ItemRow } from "./ItemRow";
import { RequestEditForm } from "./RequestEditForm";
import { RequestSummary } from "./RequestSummary";
import { StopRecurrence } from "./StopRecurrence";

const SCANNING_POLL_MS = 5_000;
const SENDING_POLL_MS = 30_000;

/** A request: header, edit and cancel, its checklist with review actions, and its emails. */
export function RequestDetailView({ requestId }: { requestId: string }) {
  const pollingInterval = useAppSelector((state) => {
    const { data } = api.endpoints.getRequest.select({ requestId })(state);
    if (data?.uploads.some((upload) => upload.status === "scanning"))
      return SCANNING_POLL_MS;
    return data?.emails.some((email) => email.status === "queued")
      ? SENDING_POLL_MS
      : 0;
  });
  const { data, error, isLoading, refetch } = useGetRequestQuery(
    { requestId },
    {
      // Opened from a notification: what it announces may be newer than the cache.
      refetchOnMountOrArgChange: true,
      pollingInterval,
      skipPollingIfUnfocused: true,
    },
  );
  const { data: me } = useMeQuery();
  const members = useListMembersQuery();
  const docTypes = useDocTypeOptions();
  const busy = useItemWritePending();
  const [editing, setEditing] = useState(false);
  const [announcement, setAnnouncement] = useState("");

  if (isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (statusOf(error) === 404)
    return <NotFound what="request" back="/dashboard" />;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;

  const { request, items, uploads, emails } = data;
  // Files whose item was removed: still listed, so they can be filed under another item.
  const unfiled = uploads.filter((upload) => upload.item_id === null);
  const closed = isClosed(request.status);
  const assigneeName = request.assigned_user_id
    ? (members.data?.items.find((m) => m.user_id === request.assigned_user_id)
        ?.full_name ?? (members.isLoading ? "…" : "A former member"))
    : "Nobody";
  const docTypeLabels = new Map(
    docTypes.options.map((o) => [o.value, o.label]),
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Link
          href={`/clients/${request.client.id}`}
          className="text-sm text-muted hover:underline"
        >
          {request.client.display_name}
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <PageHeading>{request.title}</PageHeading>
          <StatusPill
            view={requestStatusView(request.status, request.overdue)}
          />
        </div>
      </div>

      {editing ? (
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Edit request</h2>
          <RequestEditForm
            request={request}
            members={members.data?.items ?? []}
            onDone={() => setEditing(false)}
          />
        </Card>
      ) : (
        <RequestSummary
          request={request}
          assigneeName={assigneeName}
          timeZone={me?.firm.timezone}
          onEdit={closed ? undefined : () => setEditing(true)}
        />
      )}

      {request.status === "cancelled" ? null : (
        <ClientAccess request={request} />
      )}

      <section
        aria-labelledby="checklist-heading"
        className="flex flex-col gap-3"
      >
        <h2 id="checklist-heading" className="text-lg font-semibold">
          Checklist
        </h2>
        <p aria-live="polite" className="sr-only">
          {announcement}
        </p>
        <ol className="flex flex-col gap-3">
          {items.map((item, index) => (
            <ItemRow
              key={item.id}
              requestId={request.id}
              item={item}
              index={index}
              count={items.length}
              closed={closed}
              items={items}
              uploads={uploads.filter((upload) => upload.item_id === item.id)}
              busy={busy}
              refresh={refetch}
              docTypeLabel={docTypeLabels.get(item.expected_doc_type)}
              onMoved={(position) =>
                setAnnouncement(
                  `${item.title} moved to position ${position + 1} of ${items.length}.`,
                )
              }
            />
          ))}
        </ol>
        {closed ? null : (
          <AddItemForm requestId={request.id} count={items.length} />
        )}
      </section>

      {unfiled.length ? (
        <section
          aria-labelledby="unfiled-heading"
          className="flex flex-col gap-3"
        >
          <h2 id="unfiled-heading" className="text-lg font-semibold">
            Files without an item
          </h2>
          <p className="text-sm text-muted">
            Their checklist item was removed. Move them to another item to
            review them.
          </p>
          <ul className="flex flex-col gap-2">
            {unfiled.map((upload) => (
              <FileRow
                key={upload.id}
                upload={upload}
                items={items}
                closed={closed}
                refresh={refetch}
              />
            ))}
          </ul>
        </section>
      ) : null}

      <EmailTimeline emails={emails} />

      <StopRecurrence request={request} />

      {closed ? null : <CancelRequest request={request} />}
    </div>
  );
}
