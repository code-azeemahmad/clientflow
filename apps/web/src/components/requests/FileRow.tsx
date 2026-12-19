"use client";

import { ExternalLink } from "lucide-react";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  useDeleteRequestUploadMutation,
  useLazyGetDownloadUrlQuery,
  useLazyGetPreviewUrlQuery,
  type RequestItemOut,
  type UploadOut,
} from "@/lib/api/generated";
import { formatDate, formatSize } from "@/lib/format";
import { errorMessage } from "@/lib/forms";
import { UPLOAD_STATUS, type ItemAction } from "@/lib/status";

import { AiCheck } from "./AiCheck";
import { FilePreview } from "./FilePreview";
import { MoveFile } from "./MoveFile";

export type Review = {
  actions: ItemAction[];
  onAction: (action: ItemAction) => void;
};

/** One received file: state, preview, download, move and delete (by the API's rules). */
export function FileRow({
  upload,
  items,
  closed,
  refresh,
  review,
}: {
  upload: UploadOut;
  items: RequestItemOut[];
  closed: boolean;
  refresh: () => unknown; // loads the list this file came from again
  review?: Review;
}) {
  const [getDownload, downloading] = useLazyGetDownloadUrlQuery();
  const [getPreview, preview] = useLazyGetPreviewUrlQuery();
  const [remove, removing] = useDeleteRequestUploadMutation();
  const [mode, setMode] = useState<"idle" | "preview" | "move" | "delete">(
    "idle",
  );
  const [error, setError] = useState<string>();
  const isPdf = upload.content_type === "application/pdf";
  const clean = upload.status === "clean";
  const item = items.find((candidate) => candidate.id === upload.item_id);
  // Files of an accepted item stay with it: reject or reopen the item first.
  const changeable = !closed && item?.status !== "accepted";
  const pages = upload.page_count
    ? `${upload.page_count} ${upload.page_count === 1 ? "page" : "pages"}`
    : null;

  async function run(call: () => Promise<void>) {
    setError(undefined);
    try {
      await call();
    } catch (callError) {
      setError(errorMessage(callError));
    }
  }

  const download = () =>
    run(async () => {
      const { url } = await getDownload({ uploadId: upload.id }).unwrap();
      window.location.assign(url); // an attachment: the page stays where it is
    });

  // Asked for by the click, not by an effect: every URL is one audit event and lasts 60 s.
  const showImage = () => {
    setMode("preview");
    void getPreview({ uploadId: upload.id });
  };

  /**
   * A PDF gets a tab of its own, never a frame: Chrome follows a link inside a framed PDF in
   * the whole tab, so a client's file could swap ClientFlow for a fake sign-in page (D-39).
   * Opened in the click itself, or a popup blocker would stop it.
   */
  const openPdf = () => {
    const tab = window.open("", "_blank");
    if (!tab) {
      setError("Your browser blocked the new tab. Allow pop-ups, or download.");
      return;
    }
    tab.opener = null; // as `noopener`: nothing in that tab can reach this one
    void run(async () => {
      try {
        const { url } = await getPreview({ uploadId: upload.id }).unwrap();
        tab.location.replace(url);
      } catch (previewError) {
        tab.close();
        throw previewError;
      }
    });
  };

  return (
    <li className="flex flex-col gap-2 rounded-control bg-canvas p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="font-medium break-words">{upload.filename}</p>
          <p className="text-xs text-muted">
            {[
              formatSize(upload.size_bytes),
              pages,
              formatDate(upload.created_at),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <StatusPill view={UPLOAD_STATUS[upload.status]} />
      </div>
      {clean && item ? (
        <AiCheck
          upload={upload}
          item={item}
          closed={closed}
          refresh={refresh}
        />
      ) : null}
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {mode === "move" ? (
        <MoveFile
          upload={upload}
          items={items}
          onClose={() => setMode("idle")}
        />
      ) : mode === "delete" ? (
        <div
          role="group"
          aria-label={`Delete ${upload.filename}?`}
          className="flex flex-wrap items-center gap-2"
        >
          <span>Delete this file? This can&apos;t be undone.</span>
          <Button
            variant="danger"
            autoFocus
            loading={removing.isLoading}
            onClick={() =>
              void run(async () => {
                await remove({ uploadId: upload.id }).unwrap();
              })
            }
          >
            Delete
          </Button>
          <Button variant="ghost" onClick={() => setMode("idle")}>
            Keep
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {clean ? (
            <>
              <Button
                variant="secondary"
                aria-label={`Preview ${upload.filename}${isPdf ? " (opens in a new tab)" : ""}`}
                onClick={isPdf ? openPdf : showImage}
              >
                Preview
                {isPdf ? <ExternalLink aria-hidden className="size-4" /> : null}
              </Button>
              <Button
                variant="ghost"
                aria-label={`Download ${upload.filename}`}
                loading={downloading.isFetching}
                onClick={() => void download()}
              >
                Download
              </Button>
            </>
          ) : null}
          {clean && changeable && items.length > (item ? 1 : 0) ? (
            <Button
              variant="ghost"
              aria-label={`Move ${upload.filename}`}
              onClick={() => setMode("move")}
            >
              Move
            </Button>
          ) : null}
          {changeable ? (
            <Button
              variant="ghost"
              aria-label={`Delete ${upload.filename}`}
              onClick={() => setMode("delete")}
            >
              Delete
            </Button>
          ) : null}
        </div>
      )}
      {mode === "preview" ? (
        <FilePreview
          upload={upload}
          url={preview.isFetching ? undefined : preview.data?.url}
          error={preview.isFetching ? undefined : preview.error}
          review={review}
          onReload={showImage}
          onClose={() => setMode("idle")}
        />
      ) : null}
    </li>
  );
}
