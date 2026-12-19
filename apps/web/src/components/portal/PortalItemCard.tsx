"use client";

import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import type { PortalItem } from "@/lib/api/generated";
import { useUploadFile } from "@/lib/portal/useUploadFile";
import { takesFile } from "@/lib/portal/view";
import { PORTAL_ITEM_STATUS } from "@/lib/status";

import { FilePicker } from "./FilePicker";
import { NotHaveDialog } from "./NotHaveDialog";
import { PortalFile } from "./PortalFile";

/** One document: what it is, the files sent for it, and how to send or decline it. */
export function PortalItemCard({
  item,
  open,
  isDemo,
}: {
  item: PortalItem;
  open: boolean;
  isDemo: boolean;
}) {
  const { sending, error, upload, cancel } = useUploadFile(item.id, isDemo);
  const [declining, setDeclining] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusHeading = useRef(false);
  const done = item.status === "accepted" || item.status === "not_applicable";
  const outstanding = item.status === "missing" || item.status === "rejected";
  // The file being sent has its own progress row below.
  const files = item.uploads.filter((file) => file.id !== sending?.uploadId);

  // The button that opened the dialog is gone once the item is declined: keep focus here.
  useEffect(() => {
    if (declining || !focusHeading.current) return;
    focusHeading.current = false;
    heading.current?.focus();
  }, [declining]);

  return (
    <div
      id={`item-${item.id}`}
      className="flex scroll-mt-4 flex-col gap-3 rounded-card border border-border bg-surface p-4 shadow-card"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3
          ref={heading}
          tabIndex={-1}
          className="min-w-0 text-lg font-medium break-words focus:outline-none"
        >
          {item.title}
          {item.required ? null : (
            <span className="text-base font-normal text-muted">
              {" "}
              (optional)
            </span>
          )}
        </h3>
        <StatusPill view={PORTAL_ITEM_STATUS[item.status]} />
      </div>
      {item.help_text ? (
        <p className="whitespace-pre-line text-muted">{item.help_text}</p>
      ) : null}
      {item.status_note ? (
        <p className="rounded-control bg-canvas p-3 whitespace-pre-line">
          <span className="font-medium">
            {item.status === "na_proposed"
              ? "Your note: "
              : "From your accountant: "}
          </span>
          {item.status_note}
        </p>
      ) : null}

      {files.length ? (
        <ul
          aria-label={`Files for ${item.title}`}
          className="flex flex-col gap-2"
        >
          {files.map((file) => (
            <PortalFile
              key={file.id}
              upload={file}
              open={open && !done}
              onReplace={
                sending
                  ? undefined
                  : (chosen) =>
                      void upload(chosen, {
                        id: file.id,
                        makeRoom: !item.allow_multiple,
                      })
              }
            />
          ))}
        </ul>
      ) : null}

      {error ? <Alert tone="danger">{error}</Alert> : null}
      {sending ? (
        <div className="flex flex-col gap-2 rounded-control bg-canvas p-3">
          <span className="break-words">Sending {sending.name}</span>
          <div className="flex items-center gap-3">
            <progress
              aria-label={`Sending ${sending.name}`}
              max={100}
              value={sending.percent}
              className="h-2 flex-1 accent-brand"
            />
            <span className="text-sm text-muted">{sending.percent}%</span>
            <Button size="touch" variant="ghost" onClick={cancel}>
              Cancel
            </Button>
          </div>
        </div>
      ) : open && takesFile(item) ? (
        <FilePicker
          itemTitle={item.title}
          another={item.status !== "rejected" && files.length > 0}
          onFile={(file) => void upload(file)}
        />
      ) : null}

      {open && outstanding && !sending ? (
        <div>
          <Button
            size="touch"
            variant="ghost"
            aria-label={`I don't have this: ${item.title}`}
            onClick={() => setDeclining(true)}
          >
            I don&apos;t have this
          </Button>
        </div>
      ) : null}
      {declining ? (
        <NotHaveDialog
          item={item}
          onClose={() => setDeclining(false)}
          onSent={() => {
            focusHeading.current = true;
            setDeclining(false);
          }}
        />
      ) : null}
    </div>
  );
}
