"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import type { UploadOut } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

import type { Review } from "./FileRow";

/**
 * Looks at a clean photo without saving it, and reviews its item. The URL comes from the
 * storage host and lasts 60 s. PDFs never come here: they open in their own tab (D-39).
 */
export function FilePreview({
  upload,
  url,
  error,
  review,
  onReload,
  onClose,
}: {
  upload: UploadOut;
  url?: string; // missing while it loads
  error?: unknown;
  review?: Review;
  onReload: () => void;
  onClose: () => void;
}) {
  const [broken, setBroken] = useState(false);

  return (
    <Dialog title={upload.filename} onClose={onClose} wide>
      {error ? (
        <Alert tone="danger">{errorMessage(error)}</Alert>
      ) : broken ? (
        <Alert tone="danger">
          This photo can&apos;t be shown here. Close this and download it
          instead.
        </Alert>
      ) : !url ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : (
        // next/image would fetch and cache the private file on our server.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={url}
          alt={`Preview of ${upload.filename}`}
          referrerPolicy="no-referrer"
          onError={() => setBroken(true)}
          className="mx-auto max-h-[70vh] max-w-full object-contain"
        />
      )}
      {url || error ? (
        <p className="text-sm text-muted">
          Not showing?{" "}
          <button
            type="button"
            className="text-brand underline underline-offset-2"
            onClick={() => {
              setBroken(false);
              onReload();
            }}
          >
            Load it again
          </button>
        </p>
      ) : null}
      {review?.actions.length ? (
        <div className="flex flex-wrap gap-2">
          {review.actions.map((action) => (
            <Button
              key={action.target}
              variant={action.target === "accepted" ? "primary" : "secondary"}
              onClick={() => {
                onClose();
                review.onAction(action);
              }}
            >
              {action.label}
            </Button>
          ))}
        </div>
      ) : null}
    </Dialog>
  );
}
