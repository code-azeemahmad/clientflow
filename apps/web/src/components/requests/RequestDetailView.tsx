"use client";

import Link from "next/link";
import { useState } from "react";

import { useDocTypeOptions } from "@/components/templates/useDocTypeOptions";
import { NotFound } from "@/components/staff/NotFound";
import { Alert } from "@/components/ui/Alert";
import { Card } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import { StatusPill } from "@/components/ui/StatusPill";
import { useGetRequestQuery, useListMembersQuery } from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";
import { useItemWritePending } from "@/lib/requests/useItemWritePending";
import { isClosed, requestStatusView } from "@/lib/status";

import { AddItemForm } from "./AddItemForm";
import { CancelRequest } from "./CancelRequest";
import { ItemRow } from "./ItemRow";
import { RequestEditForm } from "./RequestEditForm";
import { RequestSummary } from "./RequestSummary";

/** A request: header, edit and cancel, and its checklist with review actions. */
export function RequestDetailView({ requestId }: { requestId: string }) {
  const { data, error, isLoading } = useGetRequestQuery({ requestId });
  const members = useListMembersQuery();
  const docTypes = useDocTypeOptions();
  const busy = useItemWritePending();
  const [editing, setEditing] = useState(false);
  const [announcement, setAnnouncement] = useState("");

  if (isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (statusOf(error) === 404)
    return <NotFound what="request" back="/dashboard" />;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;

  const { request, items } = data;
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
          onEdit={closed ? undefined : () => setEditing(true)}
        />
      )}

      {request.status === "draft" ? (
        <Alert tone="info">
          This request is a draft: the client has not been asked yet. Sending
          arrives with the client portal.
        </Alert>
      ) : null}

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
              busy={busy}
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

      {closed ? null : <CancelRequest request={request} />}
    </div>
  );
}
