"use client";

import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  useDeleteUploadMutation,
  type PortalUpload,
} from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { errorMessage, statusOf } from "@/lib/forms";
import { PORTAL_UPLOAD_STATE } from "@/lib/status";

/** One file the client sent: its name, state and, when the API takes it, "Remove". */
export function PortalFile({
  upload,
  open,
}: {
  upload: PortalUpload;
  open: boolean;
}) {
  const ensureCsrf = useEnsureCsrf();
  const [remove, { isLoading }] = useDeleteUploadMutation();
  const [error, setError] = useState<string>();

  async function run() {
    setError(undefined);
    try {
      await ensureCsrf();
      await remove({ uploadId: upload.id }).unwrap();
    } catch (removeError) {
      // Already gone (another tab): the list refreshes itself.
      if (statusOf(removeError) !== 404) setError(errorMessage(removeError));
    }
  }

  return (
    <li className="flex flex-col gap-1 rounded-control bg-canvas p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 flex-1 basis-40 break-words">
          {upload.filename}
        </span>
        <StatusPill view={PORTAL_UPLOAD_STATE[upload.state]} />
        {open && upload.removable ? (
          <Button
            size="touch"
            variant="ghost"
            loading={isLoading}
            aria-label={`Remove ${upload.filename}`}
            onClick={() => void run()}
          >
            Remove
          </Button>
        ) : null}
      </div>
      {upload.state === "file_rejected" ? (
        <p className="text-sm text-muted">
          It may be damaged or not really a PDF, JPG or PNG. Please send another
          copy.
        </p>
      ) : null}
      {/* Sent through an earlier link: without this, a one-file item is a dead end. */}
      {open &&
      !upload.removable &&
      (upload.state === "looks_good" || upload.state === "warning") ? (
        <p className="text-sm text-muted">
          Wrong file? It was sent from an earlier link, so ask your accountant
          to remove it.
        </p>
      ) : null}
      {upload.warning ? (
        <p className="text-sm text-muted">{upload.warning}</p>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </li>
  );
}
