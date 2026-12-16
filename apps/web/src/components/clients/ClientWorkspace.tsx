"use client";

import Link from "next/link";
import { useState } from "react";

import { NotFound } from "@/components/staff/NotFound";
import { RequestTable } from "@/components/requests/RequestTable";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, EmptyState } from "@/components/ui/Card";
import { PageHeading } from "@/components/ui/PageHeading";
import {
  useGetClientQuery,
  useUpdateClientMutation,
  type ClientOut,
} from "@/lib/api/generated";
import { toClientBody, type ClientValues } from "@/lib/clients/schemas";
import { errorMessage, statusOf } from "@/lib/forms";

import { ArchiveClient } from "./ArchiveClient";
import { ClientDetails } from "./ClientDetails";
import { ClientForm } from "./ClientForm";

function toValues(client: ClientOut): ClientValues {
  return {
    display_name: client.display_name,
    email: client.email,
    phone: client.phone ?? "",
    external_ref: client.external_ref ?? "",
    notes: client.notes ?? "",
  };
}

/** One client: details, edit, archive, and every request with its progress. */
export function ClientWorkspace({ clientId }: { clientId: string }) {
  const { data, error, isLoading } = useGetClientQuery({ clientId });
  const [update] = useUpdateClientMutation();
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState(false);

  if (isLoading) return <p className="text-sm text-muted">Loading…</p>;
  if (statusOf(error) === 404)
    return <NotFound what="client" back="/clients" />;
  if (error || !data) return <Alert tone="danger">{errorMessage(error)}</Alert>;

  const { client, requests } = data;
  const archived = client.archived_at !== null;

  async function save(values: ClientValues) {
    await update({ clientId, clientUpdate: toClientBody(values) }).unwrap();
    setEditing(false);
    setSaved(true);
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <Link href="/clients" className="text-sm text-muted hover:underline">
            Clients
          </Link>
          <PageHeading>{client.display_name}</PageHeading>
          <p className="text-sm text-muted">
            {client.email}
            {client.email_status !== "ok" ? (
              <span className="ml-2 text-danger">
                (email {client.email_status}: requests will not reach them)
              </span>
            ) : null}
          </p>
          {archived ? (
            <p className="text-sm font-medium text-warning">Archived</p>
          ) : null}
        </div>
        {archived || editing ? null : (
          <div className="flex flex-wrap gap-2">
            <Link
              href={`/requests/new?client=${client.id}`}
              className="inline-flex min-h-10 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand/90"
            >
              New request
            </Link>
            <Button
              variant="secondary"
              onClick={() => {
                setSaved(false);
                setEditing(true);
              }}
            >
              Edit details
            </Button>
          </div>
        )}
      </div>

      {saved ? <Alert tone="success">Client details saved.</Alert> : null}

      {editing ? (
        <Card>
          <h2 className="mb-3 text-lg font-semibold">Edit details</h2>
          <ClientForm
            initial={toValues(client)}
            submitLabel="Save"
            onSave={save}
            onCancel={() => setEditing(false)}
          />
        </Card>
      ) : (
        <ClientDetails client={client} />
      )}

      <section
        aria-labelledby="requests-heading"
        className="flex flex-col gap-3"
      >
        <h2 id="requests-heading" className="text-lg font-semibold">
          Requests
        </h2>
        {requests.length === 0 ? (
          <EmptyState>No requests for this client yet.</EmptyState>
        ) : (
          <RequestTable rows={requests} />
        )}
      </section>

      {archived ? null : <ArchiveClient client={client} />}
    </div>
  );
}
