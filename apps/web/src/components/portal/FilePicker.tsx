"use client";

import { Camera, Upload } from "lucide-react";
import { useId, useState, type ChangeEvent, type DragEvent } from "react";

import { ACCEPT } from "@/lib/upload";

const PICK =
  "inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-control px-4 text-base font-medium peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand";

/**
 * Choose, drop or photograph one file. Real file inputs behind labels, so the keyboard and
 * screen readers get the browser's own control. "Take photo" shows on touch devices only.
 */
export function FilePicker({
  itemTitle,
  another,
  onFile,
}: {
  itemTitle: string;
  another: boolean;
  onFile: (file: File) => void;
}) {
  const id = useId();
  const [over, setOver] = useState(false);

  function pick(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // the same file can be chosen again after an error
    if (file) onFile(file);
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    const file = event.dataTransfer.files[0];
    if (file) onFile(file);
  }

  return (
    <div
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      className={`flex flex-col gap-2 rounded-control border border-dashed p-3 ${over ? "border-brand bg-brand-soft" : "border-border"}`}
    >
      <div className="flex flex-col gap-2 sm:flex-row">
        <div className="flex flex-1 flex-col">
          <input
            id={`${id}-file`}
            type="file"
            accept={ACCEPT}
            onChange={pick}
            className="peer sr-only"
          />
          <label
            htmlFor={`${id}-file`}
            className={`${PICK} bg-brand text-white hover:bg-brand/90`}
          >
            <Upload aria-hidden className="size-4" />
            {another ? "Add another file" : "Choose a file"}
            <span className="sr-only"> for {itemTitle}</span>
          </label>
        </div>
        <div className="hidden flex-1 flex-col pointer-coarse:flex">
          <input
            id={`${id}-photo`}
            type="file"
            accept="image/jpeg,image/png"
            capture="environment"
            onChange={pick}
            className="peer sr-only"
          />
          <label
            htmlFor={`${id}-photo`}
            className={`${PICK} border border-border bg-surface hover:bg-canvas`}
          >
            <Camera aria-hidden className="size-4" />
            Take a photo
            <span className="sr-only"> for {itemTitle}</span>
          </label>
        </div>
      </div>
      <p className="text-sm text-muted">PDF, JPG or PNG</p>
    </div>
  );
}
