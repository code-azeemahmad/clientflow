"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Card, EmptyState } from "@/components/ui/Card";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { PageHeading } from "@/components/ui/PageHeading";
import { TextField } from "@/components/ui/TextField";
import {
  useCreateClientMutation,
  useListClientsQuery,
} from "@/lib/api/generated";
import { toClientBody, type ClientValues } from "@/lib/clients/schemas";
import { errorMessage } from "@/lib/forms";

import { ClientForm } from "./ClientForm";
import { ClientRows } from "./ClientRows";

const SEARCH_DELAY_MS = 300;
const MAX_SEARCH = 100;

/** Search, page through ("Load more") and add clients. */
export function ClientList() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [archived, setArchived] = useState(false);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [adding, setAdding] = useState(false);
  const [create] = useCreateClientMutation();

  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(search.trim());
      setCursors([null]); // a new search starts from the first page
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [search]);

  // The last page tells whether there is more (RTK Query shares it with ClientRows).
  const last = useListClientsQuery({
    q: q || null,
    archived,
    cursor: cursors.at(-1) ?? null,
  });
  const nextCursor = last.data?.next_cursor ?? null;

  async function save(values: ClientValues) {
    const client = await create({
      clientCreate: toClientBody(values),
    }).unwrap();
    router.push(`/clients/${client.id}`);
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <PageHeading>Clients</PageHeading>
        {adding ? null : (
          <Button onClick={() => setAdding(true)}>Add client</Button>
        )}
      </div>

      {adding ? (
        <Card>
          <h2 className="mb-3 text-lg font-semibold">New client</h2>
          <ClientForm
            submitLabel="Add client"
            onSave={save}
            onCancel={() => setAdding(false)}
          />
        </Card>
      ) : null}

      <div className="flex flex-wrap items-end gap-4">
        <div className="w-full max-w-sm">
          <TextField
            label="Search"
            type="search"
            placeholder="Name or email"
            maxLength={MAX_SEARCH}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <CheckboxField
          label="Show archived clients"
          checked={archived}
          onChange={(event) => {
            setArchived(event.target.checked);
            setCursors([null]);
          }}
        />
      </div>

      {last.error ? (
        <Alert tone="danger">{errorMessage(last.error)}</Alert>
      ) : null}
      <div className="overflow-x-auto rounded-card border border-border bg-surface shadow-card">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-border text-xs text-muted">
            <tr>
              <th scope="col" className="px-4 py-2 font-medium">
                Name
              </th>
              <th scope="col" className="px-4 py-2 font-medium">
                Email
              </th>
              <th scope="col" className="px-4 py-2 text-right font-medium">
                Open requests
              </th>
            </tr>
          </thead>
          <tbody>
            {cursors.map((cursor) => (
              <ClientRows
                key={cursor ?? "first"}
                q={q}
                archived={archived}
                cursor={cursor}
              />
            ))}
          </tbody>
        </table>
      </div>
      {last.data && cursors.length === 1 && last.data.items.length === 0 ? (
        <EmptyState>
          {q
            ? "No client matches this search."
            : archived
              ? "No archived clients."
              : "No clients yet. Add your first client to send them a request."}
        </EmptyState>
      ) : null}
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
