"use client";

import { useEffect, useRef } from "react";

import { StatusPill } from "@/components/ui/StatusPill";
import type { ReviewQueueItem } from "@/lib/api/generated";
import { formatDate } from "@/lib/format";
import { AI_DECISION, ITEM_STATUS, type StatusView } from "@/lib/status";

/** The worst AI result of the item's files, else the item's own status. */
function pillFor({ has_problem, item, uploads }: ReviewQueueItem): StatusView {
  if (!has_problem) return ITEM_STATUS[item.status];
  const mismatch = uploads.some(
    (upload) => upload.ai_check?.decision === "mismatch",
  );
  return AI_DECISION[mismatch ? "mismatch" : "unreadable"];
}

export function ReviewList({
  entries,
  selectedId,
  timeZone,
  onSelect,
}: {
  entries: ReviewQueueItem[];
  selectedId?: string;
  timeZone?: string;
  onSelect: (index: number) => void;
}) {
  return (
    <ol
      aria-label="Waiting for review"
      className="max-h-72 divide-y divide-border overflow-y-auto rounded-card border border-border bg-surface shadow-card lg:max-h-[75vh]"
    >
      {entries.map((entry, index) => (
        <Row
          key={entry.item.id}
          entry={entry}
          selected={entry.item.id === selectedId}
          timeZone={timeZone}
          onSelect={() => onSelect(index)}
        />
      ))}
    </ol>
  );
}

function Row({
  entry,
  selected,
  timeZone,
  onSelect,
}: {
  entry: ReviewQueueItem;
  selected: boolean;
  timeZone?: string;
  onSelect: () => void;
}) {
  const button = useRef<HTMLButtonElement>(null);
  // Moving with the keyboard must not leave the selected row out of sight.
  useEffect(() => {
    if (selected) button.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  return (
    <li>
      <button
        ref={button}
        type="button"
        aria-current={selected || undefined}
        onClick={onSelect}
        className={`flex w-full flex-col gap-1 border-l-4 p-3 text-left text-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand ${selected ? "border-l-brand bg-brand-soft" : "border-l-transparent hover:bg-canvas"}`}
      >
        <span className="font-medium break-words">{entry.item.title}</span>
        <span className="break-words text-muted">
          {entry.client.display_name} · {entry.request.title}
        </span>
        <span className="flex flex-wrap items-center justify-between gap-2">
          <StatusPill view={pillFor(entry)} />
          <span className="text-xs text-muted">
            since {formatDate(entry.waiting_since, timeZone)}
          </span>
        </span>
      </button>
    </li>
  );
}
