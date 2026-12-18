"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useFormContext } from "react-hook-form";

import { Alert } from "@/components/ui/Alert";
import { TextField } from "@/components/ui/TextField";
import { useGetClientQuery, useListClientsQuery } from "@/lib/api/generated";
import { errorMessage, statusOf } from "@/lib/forms";
import { isUuid } from "@/lib/ids";
import type { WizardValues } from "@/lib/requests/wizard";

const SEARCH_DELAY_MS = 300;
const SHOWN = 10;

/** Search live clients and pick one (radio list, so it works with the keyboard). */
export function ClientStep() {
  const { watch, setValue, formState } = useFormContext<WizardValues>();
  const clientId = watch("client_id");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const chosen = useGetClientQuery({ clientId }, { skip: !clientId });
  const clients = useListClientsQuery({ q: q || null, limit: SHOWN });

  useEffect(() => {
    const timer = setTimeout(() => setQ(search.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [search]);

  // A link may name a client that is gone, archived or another practice's: drop it. The
  // link's own query stays alive after the value is cleared, so the notice stays too.
  const linked = useSearchParams().get("client") ?? "";
  const fromLink = useGetClientQuery(
    { clientId: linked },
    { skip: !isUuid(linked) },
  );
  const linkUnusable =
    statusOf(fromLink.error) === 404 ||
    (fromLink.data !== undefined && fromLink.data.client.archived_at !== null);
  useEffect(() => {
    if (linkUnusable && clientId === linked) setValue("client_id", "");
  }, [linkUnusable, clientId, linked, setValue]);

  const error = formState.errors.client_id?.message;
  return (
    <fieldset className="flex flex-col gap-4">
      <legend className="mb-2 text-lg font-semibold">
        Who is this request for?
      </legend>
      {linkUnusable && !clientId ? (
        <Alert tone="info">
          The client in the link can&apos;t receive requests (archived or not
          found). Choose another client.
        </Alert>
      ) : null}
      {chosen.data && chosen.data.client.archived_at === null ? (
        <p className="text-sm">
          Selected:{" "}
          <span className="font-medium">{chosen.data.client.display_name}</span>{" "}
          <span className="text-muted">({chosen.data.client.email})</span>
        </p>
      ) : null}
      <div className="max-w-sm">
        <TextField
          label="Search clients"
          type="search"
          placeholder="Name or email"
          maxLength={100}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      {clients.error ? (
        <Alert tone="danger">{errorMessage(clients.error)}</Alert>
      ) : null}
      {error ? (
        <p id="client-error" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div
        role="radiogroup"
        aria-label="Clients"
        aria-describedby={error ? "client-error" : undefined}
        className="flex flex-col divide-y divide-border rounded-control border border-border"
      >
        {clients.data?.items.map((client) => (
          <label
            key={client.id}
            className="flex min-h-10 cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-canvas"
          >
            <input
              type="radio"
              name="client"
              value={client.id}
              checked={clientId === client.id}
              onChange={() =>
                setValue("client_id", client.id, { shouldValidate: true })
              }
              className="accent-brand"
            />
            <span className="font-medium">{client.display_name}</span>
            <span className="text-muted">{client.email}</span>
          </label>
        ))}
        {clients.data?.items.length === 0 ? (
          <p className="px-3 py-2 text-sm text-muted">
            No client matches. Add clients on the Clients page.
          </p>
        ) : null}
      </div>
    </fieldset>
  );
}
