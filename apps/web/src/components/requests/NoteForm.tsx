"use client";

import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { TextAreaField } from "@/components/ui/TextAreaField";
import { MAX_NOTE } from "@/lib/requests/schemas";
import type { ItemAction } from "@/lib/status";

/** The note a review action needs (reject) or may have (not needed). */
export function NoteForm({
  action,
  loading,
  disabled = false,
  error,
  onSubmit,
  onBack,
}: {
  action: ItemAction;
  loading: boolean;
  disabled?: boolean; // the decision can no longer be sent; the text stays
  error?: string; // what the API said about the note
  onSubmit: (note: string) => void;
  onBack: () => void;
}) {
  const [note, setNote] = useState("");
  const [missing, setMissing] = useState(false);

  return (
    <div className="flex flex-col gap-2">
      <TextAreaField
        label={
          action.note === "required"
            ? "What should the client send instead?"
            : "Note for the client (optional)"
        }
        hint="The client sees this note. Links are not allowed."
        rows={2}
        maxLength={MAX_NOTE}
        autoFocus
        value={note}
        error={missing ? "Tell the client what to send instead." : error}
        onChange={(event) => setNote(event.target.value)}
      />
      <div className="flex gap-2">
        <Button
          variant={action.target === "rejected" ? "danger" : "primary"}
          loading={loading}
          disabled={disabled}
          onClick={() => {
            const trimmed = note.trim();
            const refused = action.note === "required" && !trimmed;
            setMissing(refused);
            if (!refused) onSubmit(trimmed);
          }}
        >
          {action.label}
        </Button>
        <Button variant="ghost" onClick={onBack}>
          Back
        </Button>
      </div>
    </div>
  );
}
