"use client";

import { useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { EmptyState } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { CheckboxField } from "@/components/ui/CheckboxField";
import { PageHeading } from "@/components/ui/PageHeading";
import {
  useGetReviewQueueQuery,
  useMeQuery,
  type ReviewQueueItem,
} from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

import { ReviewDetail } from "./ReviewDetail";
import { ReviewList } from "./ReviewList";

const SHOWN = 50; // reviewed items leave the queue, so the rest move up by themselves
const POLL_MS = 30_000;
const SETTING = "cf_review_shortcuts";

/** Everything waiting for a decision, over all open requests: problems first, then oldest. */
export function ReviewQueue() {
  const { data, error, isLoading, refetch } = useGetReviewQueueQuery(
    { limit: SHOWN },
    {
      refetchOnMountOrArgChange: true,
      pollingInterval: POLL_MS,
      skipPollingIfUnfocused: true,
    },
  );
  const { data: me } = useMeQuery();
  const [selected, setSelected] = useState<{
    entry: ReviewQueueItem;
    index: number;
  }>();
  const [decidedId, setDecidedId] = useState<string>();
  const [heard, setHeard] = useState("");
  const [shortcuts, setShortcuts] = useState(readSetting);
  const panel = useRef<HTMLDivElement>(null);
  const previousId = useRef<string>(undefined);

  const entries = data?.items ?? [];
  const selectedId = selected?.entry.item.id;
  const found = entries.findIndex(({ item }) => item.id === selectedId);
  // Decided by a colleague, or the client took the file back. It stays in view, with any note
  // being written: sliding the next item in would put it under a key meant for this one.
  const gone = Boolean(
    data && selected && found < 0 && selectedId !== decidedId,
  );
  const index =
    found >= 0 ? found : Math.min(selected?.index ?? 0, entries.length - 1);
  const current = gone ? selected?.entry : entries[index];
  if (
    current &&
    !gone &&
    (current !== selected?.entry || index !== selected.index)
  )
    setSelected({ entry: current, index });

  // The buttons of an item decided here are gone: keep the keyboard user on the next one.
  const currentId = current?.item.id;
  useEffect(() => {
    const before = previousId.current;
    previousId.current = currentId;
    if (before !== undefined && before !== currentId && before === decidedId)
      panel.current?.focus();
  }, [currentId, decidedId]);

  function select(next: number) {
    const entry = entries[next];
    if (!entry) return;
    setSelected({ entry, index: next });
    setDecidedId(undefined);
    setHeard(
      `${entry.item.title}, ${entry.client.display_name}, ${next + 1} of ${entries.length}`,
    );
  }

  /** Leaves an item that is gone: to the one that took its place, or the empty queue. */
  function leaveGone() {
    if (entries.length) select(index);
    else setSelected(undefined);
    panel.current?.focus();
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <PageHeading>Review</PageHeading>
          <p className="mt-1 text-sm text-muted">
            The AI check is advice: nothing is accepted until you accept it.
          </p>
        </div>
        <CheckboxField
          label="Keyboard shortcuts: J next, K previous, A accept, R reject"
          checked={shortcuts}
          onChange={(event) => {
            setShortcuts(event.target.checked);
            saveSetting(event.target.checked);
          }}
        />
      </div>
      <p aria-live="polite" className="sr-only">
        {heard}
      </p>
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {data ? (
        <div className="grid items-start gap-4 lg:grid-cols-[20rem_minmax(0,1fr)]">
          {entries.length ? (
            <div className="flex flex-col gap-2">
              <ReviewList
                entries={entries}
                selectedId={currentId}
                timeZone={me?.firm.timezone}
                onSelect={select}
              />
              {data.next_cursor ? (
                <p className="text-xs text-muted">
                  The first {entries.length} are shown. More appear as you
                  review.
                </p>
              ) : null}
            </div>
          ) : null}
          <div
            ref={panel}
            tabIndex={-1}
            role="region"
            aria-label={
              current ? `Selected item: ${current.item.title}` : "Selected item"
            }
            className={`flex flex-col gap-3 focus:outline-none ${entries.length ? "" : "lg:col-span-2"}`}
          >
            <div aria-live="polite">
              {gone ? (
                <Alert tone="warning">
                  This item is no longer waiting: someone decided it, or the
                  client changed it.
                </Alert>
              ) : null}
            </div>
            {gone ? (
              <div>
                <Button onClick={leaveGone}>
                  {entries.length ? "Show the next item" : "Close this item"}
                </Button>
              </div>
            ) : null}
            {current ? (
              <ReviewDetail
                key={current.item.id}
                entry={current}
                gone={gone}
                shortcuts={shortcuts}
                refresh={refetch}
                // From an item that is gone, "next" is the one that took its place.
                onMove={(step) =>
                  select(gone && step === 1 ? index : index + step)
                }
                onDecided={() => setDecidedId(current.item.id)}
              />
            ) : (
              <EmptyState>
                Nothing to review. Documents show here as clients send them.
              </EmptyState>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Single keys can clash with speech control, so they can be turned off (WCAG 2.1.4). */
function readSetting(): boolean {
  if (typeof window === "undefined") return true;
  try {
    return window.localStorage.getItem(SETTING) !== "off";
  } catch {
    return true; // storage blocked by the browser
  }
}

function saveSetting(on: boolean): void {
  try {
    window.localStorage.setItem(SETTING, on ? "on" : "off");
  } catch {
    // Storage blocked: the choice lasts until the page closes.
  }
}
