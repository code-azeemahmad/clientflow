"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { TextAreaField } from "@/components/ui/TextAreaField";
import {
  useProposeNotApplicableMutation,
  type PortalItem,
} from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { errorMessage, problemOf } from "@/lib/forms";
import { MAX_NOTE } from "@/lib/requests/schemas";

/** "I don't have this": a short note for the practice, who confirm or ask again. */
export function NotHaveDialog({
  item,
  onClose,
  onSent,
}: {
  item: PortalItem;
  onClose: () => void;
  onSent: () => void;
}) {
  const ensureCsrf = useEnsureCsrf();
  const [propose, { isLoading }] = useProposeNotApplicableMutation();
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string>();
  const [error, setError] = useState<string>();

  async function send() {
    const trimmed = note.trim();
    setError(undefined);
    if (!trimmed) {
      setNoteError("Please add a few words, so your accountant knows why.");
      return;
    }
    setNoteError(undefined);
    try {
      await ensureCsrf();
      await propose({
        itemId: item.id,
        notApplicableIn: { note: trimmed },
      }).unwrap();
      onSent();
    } catch (sendError) {
      const onNote = problemOf(sendError)?.errors?.find(
        (fieldError) => fieldError.field === "note",
      );
      if (onNote) setNoteError(onNote.message);
      else setError(errorMessage(sendError));
    }
  }

  return (
    <Dialog title={`You don't have: ${item.title}`} onClose={onClose}>
      {error ? <Alert tone="danger">{error}</Alert> : null}
      <TextAreaField
        label="Why don't you have it?"
        hint="For example: I had no employees this year."
        data-autofocus
        maxLength={MAX_NOTE}
        value={note}
        error={noteError}
        onChange={(event) => setNote(event.target.value)}
      />
      <div className="flex flex-wrap gap-2">
        <Button size="touch" loading={isLoading} onClick={() => void send()}>
          Tell my accountant
        </Button>
        <Button size="touch" variant="ghost" onClick={onClose}>
          Go back
        </Button>
      </div>
    </Dialog>
  );
}
