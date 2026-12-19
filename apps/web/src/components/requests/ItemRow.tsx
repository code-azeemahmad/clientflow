"use client";

import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import { TextAreaField } from "@/components/ui/TextAreaField";
import {
  useDeleteItemMutation,
  useUpdateItemMutation,
  type RequestItemOut,
  type UploadOut,
} from "@/lib/api/generated";
import { errorMessage, problemOf } from "@/lib/forms";
import { MAX_NOTE } from "@/lib/requests/schemas";
import { ITEM_STATUS, itemActions, type ItemAction } from "@/lib/status";

import { FileRow } from "./FileRow";

type Mode =
  { kind: "idle" } | { kind: "note"; action: ItemAction } | { kind: "remove" };

/**
 * One checklist item: status, review actions (by the API's rules), reorder and remove.
 * `busy` is true while any item write is in flight, so moves never start from stale indexes.
 */
export function ItemRow({
  requestId,
  item,
  index,
  count,
  closed,
  busy,
  items,
  uploads,
  docTypeLabel,
  onMoved,
}: {
  requestId: string;
  item: RequestItemOut;
  index: number;
  count: number;
  closed: boolean;
  busy: boolean;
  items: RequestItemOut[];
  uploads: UploadOut[];
  docTypeLabel?: string;
  onMoved: (position: number) => void;
}) {
  const [update] = useUpdateItemMutation();
  const [remove] = useDeleteItemMutation();
  const [mode, setMode] = useState<Mode>({ kind: "idle" });
  const [pending, setPending] = useState<string>();
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string>();
  const [error, setError] = useState<string>();
  const heading = useRef<HTMLHeadingElement>(null);
  const focusAfterMove = useRef(false);
  const number = index + 1;

  // A moved row re-renders at its new place: keep the keyboard user on it.
  useEffect(() => {
    if (!focusAfterMove.current) return;
    focusAfterMove.current = false;
    heading.current?.focus();
  }, [index]);

  async function run(label: string, call: () => Promise<unknown>) {
    setError(undefined);
    setNoteError(undefined);
    setPending(label);
    try {
      await call();
      setMode({ kind: "idle" });
      setNote("");
      return true;
    } catch (callError) {
      const onNote = problemOf(callError)?.errors?.find(
        (fieldError) => fieldError.field === "status_note",
      );
      if (onNote && mode.kind === "note") setNoteError(onNote.message);
      else setError(errorMessage(callError));
      return false;
    } finally {
      setPending(undefined);
    }
  }

  function act(action: ItemAction) {
    if (action.note !== "none") {
      setNote("");
      setNoteError(undefined);
      setMode({ kind: "note", action });
      return;
    }
    void run(action.target, () =>
      update({
        requestId,
        itemId: item.id,
        itemUpdate: { status: action.target },
      }).unwrap(),
    );
  }

  function confirmNote(action: ItemAction) {
    const trimmed = note.trim();
    if (action.note === "required" && !trimmed) {
      setNoteError("Tell the client what to send instead.");
      return;
    }
    void run(action.target, () =>
      update({
        requestId,
        itemId: item.id,
        itemUpdate: {
          status: action.target,
          ...(trimmed ? { status_note: trimmed } : {}),
        },
      }).unwrap(),
    );
  }

  async function move(position: number) {
    const moved = await run("move", () =>
      update({ requestId, itemId: item.id, itemUpdate: { position } }).unwrap(),
    );
    if (moved) {
      focusAfterMove.current = true;
      onMoved(position);
    }
  }

  return (
    <li className="flex flex-col gap-3 rounded-card border border-border bg-surface p-4 shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3
            ref={heading}
            tabIndex={-1}
            className="font-medium focus:outline-none"
          >
            <span className="text-muted">{number}. </span>
            {item.title}
          </h3>
          <p className="text-xs text-muted">
            {docTypeLabel ?? item.expected_doc_type} ·{" "}
            {item.required ? "Required" : "Optional"}
            {item.allow_multiple ? " · several files" : ""}
          </p>
          {item.help_text ? (
            <p className="text-sm whitespace-pre-line text-muted">
              {item.help_text}
            </p>
          ) : null}
        </div>
        <StatusPill view={ITEM_STATUS[item.status]} />
      </div>

      {item.status_note ? (
        <p className="rounded-control bg-canvas p-2 text-sm whitespace-pre-line">
          <span className="font-medium">
            {item.status === "na_proposed"
              ? "The client says: "
              : item.status === "received"
                ? "Sent again after you asked: "
                : "Note for the client: "}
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
              items={items}
              closed={closed}
              // Reviewed while looking at the file; a note still needs the row's form.
              review={
                closed || busy
                  ? undefined
                  : { actions: itemActions(item.status), onAction: act }
              }
            />
          ))}
        </ul>
      ) : (
        <p className="text-xs text-muted">No files yet.</p>
      )}

      {error ? <Alert tone="danger">{error}</Alert> : null}

      {closed ? null : mode.kind === "note" ? (
        <div className="flex flex-col gap-2">
          <TextAreaField
            label={
              mode.action.note === "required"
                ? "What should the client send instead?"
                : "Note for the client (optional)"
            }
            hint="The client sees this note. Links are not allowed."
            rows={2}
            maxLength={MAX_NOTE}
            autoFocus
            value={note}
            error={noteError}
            onChange={(event) => setNote(event.target.value)}
          />
          <div className="flex gap-2">
            <Button
              variant={mode.action.target === "rejected" ? "danger" : "primary"}
              loading={pending === mode.action.target}
              onClick={() => confirmNote(mode.action)}
            >
              {mode.action.label}
            </Button>
            <Button variant="ghost" onClick={() => setMode({ kind: "idle" })}>
              Back
            </Button>
          </div>
        </div>
      ) : mode.kind === "remove" ? (
        <div
          className="flex flex-wrap items-center gap-2"
          role="group"
          aria-label={`Remove ${item.title}?`}
        >
          <span className="text-sm">Remove {item.title}?</span>
          <Button
            variant="danger"
            autoFocus
            loading={pending === "remove"}
            onClick={() =>
              void run("remove", () =>
                remove({ requestId, itemId: item.id }).unwrap(),
              )
            }
          >
            Remove
          </Button>
          <Button variant="ghost" onClick={() => setMode({ kind: "idle" })}>
            Keep
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-2">
            {itemActions(item.status).map((action) => (
              <Button
                key={action.target}
                variant={action.target === "accepted" ? "primary" : "secondary"}
                loading={pending === action.target}
                disabled={busy}
                aria-label={`${action.label}: ${item.title}`}
                onClick={() => act(action)}
              >
                {action.label}
              </Button>
            ))}
          </div>
          <div className="flex gap-1">
            <Button
              variant="ghost"
              aria-label={`Move ${item.title} up`}
              disabled={index === 0 || busy}
              onClick={() => void move(index - 1)}
            >
              <ArrowUp aria-hidden className="size-4" />
            </Button>
            <Button
              variant="ghost"
              aria-label={`Move ${item.title} down`}
              disabled={index === count - 1 || busy}
              onClick={() => void move(index + 1)}
            >
              <ArrowDown aria-hidden className="size-4" />
            </Button>
            <Button
              variant="ghost"
              aria-label={`Remove ${item.title}`}
              disabled={count === 1 || busy}
              onClick={() => setMode({ kind: "remove" })}
            >
              <Trash2 aria-hidden className="size-4" />
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}
