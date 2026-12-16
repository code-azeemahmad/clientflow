"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ConfirmAction } from "@/components/ui/ConfirmAction";
import { useArchiveClientMutation, type ClientOut } from "@/lib/api/generated";
import { errorMessage, problemOf } from "@/lib/forms";

/**
 * Archive after an inline confirmation. With open requests the API refuses (409) until the
 * user agrees to cancel them too (owner decision 2026-12-15).
 */
export function ArchiveClient({ client }: { client: ClientOut }) {
  const [archive, { isLoading }] = useArchiveClientMutation();
  const [needsCancel, setNeedsCancel] = useState(false);
  const [error, setError] = useState<string>();

  async function run(cancelOpenRequests: boolean) {
    setError(undefined);
    try {
      await archive({
        clientId: client.id,
        body: { cancel_open_requests: cancelOpenRequests },
      }).unwrap();
      setNeedsCancel(false);
    } catch (archiveError) {
      if (problemOf(archiveError)?.code === "client_has_open_requests") {
        setNeedsCancel(true);
        return;
      }
      setError(errorMessage(archiveError));
    }
  }

  if (!needsCancel) {
    return (
      <ConfirmAction
        id="archive-client"
        title="Archive client"
        description="Archived clients leave your lists and their email address can be used again. Their requests and documents are kept."
        trigger={`Archive ${client.display_name}`}
        question={`Archive ${client.display_name}?`}
        confirm="Archive"
        busy={isLoading}
        error={error}
        onConfirm={() => void run(false)}
      />
    );
  }

  return (
    <section
      aria-labelledby="archive-client-heading"
      className="flex flex-col gap-3 border-t border-border pt-6"
    >
      <h2 id="archive-client-heading" className="text-lg font-semibold">
        Archive client
      </h2>
      <Alert tone="info">
        {client.display_name} still has open requests. Archiving cancels them:
        the client can no longer upload to them.
      </Alert>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="danger"
          autoFocus
          loading={isLoading}
          onClick={() => void run(true)}
        >
          Cancel open requests and archive
        </Button>
        <Button variant="ghost" onClick={() => setNeedsCancel(false)}>
          Keep the client
        </Button>
      </div>
    </section>
  );
}
