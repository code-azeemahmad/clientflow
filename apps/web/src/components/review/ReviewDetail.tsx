"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { FileRow } from "@/components/requests/FileRow";
import { NoteForm } from "@/components/requests/NoteForm";
import { useDocTypeOptions } from "@/components/templates/useDocTypeOptions";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import {
  useUpdateItemMutation,
  type ReviewQueueItem,
} from "@/lib/api/generated";
import { formatDay } from "@/lib/format";
import { errorMessage, problemOf } from "@/lib/forms";
import { formatPeriod } from "@/lib/requests/aiCheck";
import { ITEM_STATUS, itemActions, type ItemAction } from "@/lib/status";

import { useShortcuts } from "./useShortcuts";

/** A second press or click must not decide the next item, which just slid in. */
const SETTLE_MS = 500;

const DECISION_KEYS: Partial<Record<string, ItemAction["target"]>> = {
  a: "accepted",
  r: "rejected",
};

/** The selected item: what was asked for, its files with the AI result, and the decision. */
export function ReviewDetail({
  entry,
  gone,
  shortcuts,
  refresh,
  onMove,
  onDecided,
}: {
  entry: ReviewQueueItem;
  gone: boolean; // no longer in the queue: shown as it was, with nothing to decide
  shortcuts: boolean;
  refresh: () => unknown;
  onMove: (step: 1 | -1) => void;
  onDecided: () => void;
}) {
  const { request, client, item, uploads } = entry;
  const { options } = useDocTypeOptions();
  const [update, { isLoading }] = useUpdateItemMutation();
  const [target, setTarget] = useState<ItemAction["target"]>();
  const [noting, setNoting] = useState<ItemAction>();
  const [noteError, setNoteError] = useState<string>();
  const [error, setError] = useState<string>();
  // Decided: the buttons stay off until the refreshed queue takes this item away.
  const [decided, setDecided] = useState(false);
  const deciding = useRef(false); // `isLoading` is a render behind: two quick keys would both pass
  const [settled, setSettled] = useState(false);
  const files = uploads
    .map(({ id }) => id)
    .sort()
    .join();
  const [seenFiles, setSeenFiles] = useState(files);
  const filesChanged = files !== seenFiles;
  const busy = isLoading || decided;
  // Decide only what the person has had in front of them, by key or by button.
  const ready = settled && !filesChanged && !busy && !gone;
  const actions = itemActions(item.status);
  const typeLabel = options.find(
    ({ value }) => value === item.expected_doc_type,
  )?.label;

  useEffect(() => {
    const timer = setTimeout(() => setSettled(true), SETTLE_MS);
    return () => clearTimeout(timer);
  }, []);

  async function decide(action: ItemAction, note = "") {
    if (deciding.current) return;
    deciding.current = true;
    setError(undefined);
    setNoteError(undefined);
    setTarget(action.target);
    try {
      await update({
        requestId: request.id,
        itemId: item.id,
        itemUpdate: {
          status: action.target,
          ...(note ? { status_note: note } : {}),
        },
      }).unwrap();
      setDecided(true);
      onDecided();
    } catch (callError) {
      const onNote = problemOf(callError)?.errors?.find(
        (fieldError) => fieldError.field === "status_note",
      );
      if (onNote) setNoteError(onNote.message);
      else {
        setError(errorMessage(callError));
        void refresh(); // a colleague may have decided it first
      }
    } finally {
      deciding.current = false;
    }
  }

  function act(action: ItemAction) {
    if (!ready) return;
    setNoteError(undefined);
    if (action.note === "none") void decide(action);
    else setNoting(action);
  }

  useShortcuts(shortcuts, (key) => {
    if (noting) return false; // moving on would throw the note away
    if (key === "j" || key === "k") {
      onMove(key === "j" ? 1 : -1);
      return true;
    }
    const wanted = DECISION_KEYS[key];
    const action = actions.find(({ target }) => target === wanted);
    if (!action || !ready) return false;
    act(action);
    return true;
  });

  return (
    <div className="flex flex-col gap-4 rounded-card border border-border bg-surface p-4 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold break-words">{item.title}</h2>
          <p className="text-sm text-muted">
            {client.display_name} ·{" "}
            <Link
              href={`/requests/${request.id}`}
              className="text-brand underline underline-offset-2"
            >
              {request.title}
            </Link>
          </p>
          <p className="text-sm text-muted">
            {[
              typeLabel,
              request.period_start && request.period_end
                ? formatPeriod(request.period_start, request.period_end)
                : null,
              `due ${formatDay(request.due_date)}`,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <StatusPill view={ITEM_STATUS[item.status]} />
      </div>

      {item.status_note ? (
        <p className="rounded-control bg-canvas p-2 text-sm whitespace-pre-line">
          <span className="font-medium">
            {item.status === "na_proposed"
              ? "The client says: "
              : "Sent again after you asked: "}
          </span>
          {item.status_note}
        </p>
      ) : null}

      {uploads.length ? (
        <ul
          aria-label={`Files for ${item.title}`}
          className="flex flex-col gap-2"
        >
          {uploads.map((upload) => (
            <FileRow
              key={upload.id}
              upload={upload}
              items={[item]}
              closed={gone}
              refresh={refresh}
              review={
                busy || gone || filesChanged
                  ? undefined
                  : { actions, onAction: act }
              }
            />
          ))}
        </ul>
      ) : null}

      {filesChanged && !gone ? (
        <Alert tone="warning">
          The files changed while this was open. Please look again.{" "}
          <button
            type="button"
            className="underline underline-offset-2"
            onClick={() => setSeenFiles(files)}
          >
            OK
          </button>
        </Alert>
      ) : null}
      {error ? <Alert tone="danger">{error}</Alert> : null}
      {noting ? (
        <NoteForm
          key={noting.target}
          action={noting}
          loading={busy}
          disabled={gone || filesChanged}
          error={noteError}
          onSubmit={(note) => void decide(noting, note)}
          onBack={() => setNoting(undefined)}
        />
      ) : gone ? null : (
        <div className="flex flex-wrap gap-2">
          {actions.map((action) => (
            <Button
              key={action.target}
              variant={action.target === "accepted" ? "primary" : "secondary"}
              disabled={!ready}
              loading={busy && target === action.target}
              onClick={() => act(action)}
            >
              {action.label}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
