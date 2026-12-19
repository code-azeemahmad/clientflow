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

/** The file a new one replaces. `makeRoom`: the item takes one file, so the old one goes first. */
export type Replaces = { id: string; makeRoom: boolean };

const RETRY_DELAY_MS = 1_000;
const EARLIER_REMOVED =
  "Your earlier file was removed to make room, so please send one again.";
const EARLIER_KEPT =
  "Your new file was sent, but the earlier one couldn't be removed. Use Remove to take it away.";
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

  /** The file's state; undefined when the answer that would tell was lost. */
  async function finish(uploadId: string) {
    try {
      return (await complete({ uploadId }).unwrap()).state;
    } catch (firstError) {
      const status = statusOf(firstError);
      if (status !== undefined && status < 500) throw firstError;
      // No answer, or a server hiccup: the first call may have gone through.
      await new Promise((resolve) => setTimeout(resolve, RETRY_DELAY_MS));
      try {
        return (await complete({ uploadId }).unwrap()).state;
      } catch (secondError) {
        if (problemOf(secondError)?.code !== "upload_not_pending")
          throw secondError;
        return undefined;
      }
    }
  }

  async function removeOld(uploadId: string) {
    try {
      await remove({ uploadId }).unwrap();
    } catch (removeError) {
      if (statusOf(removeError) !== 404) throw removeError; // 404: already gone
    }
  }

  async function upload(file: File, replaces?: Replaces) {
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
    let madeRoom = false;
    try {
      await ensureCsrf();
      if (replaces?.makeRoom) {
        await removeOld(replaces.id);
        madeRoom = true;
      }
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
      const state = await finish(uploadId);
      // Only a file the API took is worth giving up the earlier one for.
      if (replaces && !madeRoom && state === "checking")
        await removeOld(replaces.id).catch(() => setError(EARLIER_KEPT));
    } catch (uploadError) {
      // A cancelled transfer is what the client asked for, not an error.
      const problem = abort.signal.aborted
        ? ""
        : uploadError instanceof PutFailedError
          ? INTERRUPTED
          : errorMessage(uploadError);
      const message = madeRoom
        ? `${problem} ${EARLIER_REMOVED}`.trim()
        : problem;
      if (message) setError(message);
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
