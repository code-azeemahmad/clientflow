"use client";

import { useId, useState } from "react";

import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  useDeleteUploadMutation,
  type PortalUpload,
} from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { errorMessage, statusOf } from "@/lib/forms";
import { PORTAL_UPLOAD_STATE } from "@/lib/status";
import { ACCEPT } from "@/lib/upload";

/** One file the client sent: its name, state and, when the API takes it, "Remove" or "Replace". */
export function PortalFile({
  upload,
  open,
  onReplace,
}: {
  upload: PortalUpload;
  open: boolean;
  onReplace?: (file: File) => void; // missing while another file is being sent
}) {
  const inputId = useId();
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
      {upload.warning ? <p>{upload.warning}</p> : null}
      {open && upload.removable && upload.state === "warning" && onReplace ? (
        <div>
          <input
            id={inputId}
            type="file"
            accept={ACCEPT}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = ""; // the same file can be chosen again
              if (file) onReplace(file);
            }}
            className="peer sr-only"
          />
          <label
            htmlFor={inputId}
            className="inline-flex min-h-11 cursor-pointer items-center rounded-control border border-border bg-surface px-4 font-medium peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand hover:bg-canvas"
          >
            Replace file<span className="sr-only">: {upload.filename}</span>
          </label>
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </li>
  );
}
