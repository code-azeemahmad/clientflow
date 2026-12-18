"use client";

import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { SelectField } from "@/components/ui/SelectField";
import {
  useMoveUploadMutation,
  type RequestItemOut,
  type UploadOut,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

/** File an upload under another item of the same request. */
export function MoveFile({
  upload,
  items,
  onClose,
}: {
  upload: UploadOut;
  items: RequestItemOut[];
  onClose: () => void;
}) {
  const [move, { isLoading }] = useMoveUploadMutation();
  const targets = items.filter(
    (item) =>
      item.id !== upload.item_id &&
      item.status !== "accepted" &&
      item.status !== "not_applicable",
  );
  const [itemId, setItemId] = useState(targets[0]?.id ?? "");
  const [error, setError] = useState<string>();

  async function run() {
    setError(undefined);
    try {
      await move({
        uploadId: upload.id,
        uploadMove: { item_id: itemId },
      }).unwrap();
      onClose();
    } catch (moveError) {
      setError(errorMessage(moveError));
    }
  }

  if (targets.length === 0)
    return (
      <div className="flex flex-wrap items-center gap-2">
        <span>Every other item is already done.</span>
        <Button variant="ghost" autoFocus onClick={onClose}>
          Back
        </Button>
      </div>
    );
  return (
    <div className="flex flex-col gap-2">
      {error ? <Alert tone="danger">{error}</Alert> : null}
      <SelectField
        label={`Move ${upload.filename} to`}
        autoFocus
        value={itemId}
        onChange={(event) => setItemId(event.target.value)}
        options={targets.map(({ id, title }) => ({ value: id, label: title }))}
      />
      <div className="flex gap-2">
        <Button loading={isLoading} onClick={() => void run()}>
          Move file
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Back
        </Button>
      </div>
    </div>
  );
}
