"use client";

import { useEffect, useRef, useState } from "react";

import {
  useCompleteUploadMutation,
  useCreateUploadMutation,
  useDeleteUploadMutation,
} from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { errorMessage, problemOf, statusOf } from "@/lib/forms";
import { checkFile, PutFailedError, putFile } from "@/lib/upload";

export type Sending = { name: string; percent: number; uploadId?: string };

const RETRY_DELAY_MS = 1_000;
const INTERRUPTED =
  "The upload was interrupted. Check your connection and try again.";

/** Upload one file to one item: presign, PUT with progress, complete. One at a time. */
export function useUploadFile(itemId: string, isDemo: boolean) {
  const ensureCsrf = useEnsureCsrf();
  const [create] = useCreateUploadMutation();
  const [complete] = useCompleteUploadMutation();
  const [remove] = useDeleteUploadMutation();
  const [sending, setSending] = useState<Sending>();
  const [error, setError] = useState<string>();
  const controller = useRef<AbortController>(null);
  const busy = useRef(false); // `sending` is a render behind: two quick drops would both pass

  // Leaving the page stops the transfer; the hourly cleanup removes the unfinished row.
  useEffect(() => () => controller.current?.abort(), []);

  async function finish(uploadId: string) {
    try {
      await complete({ uploadId }).unwrap();
    } catch (firstError) {
      const status = statusOf(firstError);
      if (status !== undefined && status < 500) throw firstError;
      // No answer, or a server hiccup: the first call may have gone through.
      await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
      try {
        await complete({ uploadId }).unwrap();
      } catch (secondError) {
        if (problemOf(secondError)?.code !== "upload_not_pending")
          throw secondError;
      }
    }
  }

  async function upload(file: File) {
    if (busy.current) return;
    setError(undefined);
    const checked = checkFile(file, isDemo);
    if ("problem" in checked) {
      setError(checked.problem);
      return;
    }
    const { name, type, size } = checked.file;
    busy.current = true;
    const abort = new AbortController();
    controller.current = abort;
    setSending({ name, percent: 0 });
    let uploadId: string | undefined;
    try {
      await ensureCsrf();
      const created = await create({
        uploadCreate: {
          item_id: itemId,
          filename: name,
          content_type: type,
          size_bytes: size,
        },
      }).unwrap();
      uploadId = created.upload_id;
      setSending({ name, percent: 0, uploadId });
      await putFile({
        url: created.url,
        headers: created.headers,
        file,
        signal: abort.signal,
        onProgress: (percent) => setSending({ name, percent, uploadId }),
      });
      await finish(uploadId);
    } catch (uploadError) {
      // A cancelled transfer is what the client asked for, not an error.
      if (!abort.signal.aborted)
        setError(
          uploadError instanceof PutFailedError
            ? INTERRUPTED
            : errorMessage(uploadError),
        );
      // Free the item for another try; if this fails too, the row shows with "Remove".
      if (uploadId) await remove({ uploadId });
    } finally {
      busy.current = false;
      setSending(undefined);
    }
  }

  return {
    sending,
    error,
    upload,
    cancel: () => controller.current?.abort(),
  };
}
