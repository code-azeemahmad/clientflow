"use client";

import { useEffect, useEffectEvent, useState } from "react";

import type { UploadOut } from "@/lib/api/generated";

const AI_POLL_MS = 4_000;
/** How long a result is worth waiting for; as the portal's own wait (`AI_CHECK_WAIT`). */
export const AI_WAIT_MS = 60_000;

/**
 * Waits for an AI result: the first one of a file scanned just now, or a new one after "Check
 * again" (`ask`). Refreshes until `checked_at` changes, then stops; also stops after a minute,
 * because a failed re-check keeps the earlier result.
 */
export function useAiWait(
  upload: UploadOut,
  expected: boolean,
  refresh: () => unknown,
) {
  const checkedAt = upload.ai_check?.checked_at ?? null;
  const [openedAt] = useState(() => Date.now());
  const [asked, setAsked] = useState<{ before: string | null; turn: number }>();
  const [expired, setExpired] = useState<string>();

  const first =
    expected &&
    checkedAt === null &&
    upload.scanned_at !== null &&
    Date.parse(upload.scanned_at) > openedAt - AI_WAIT_MS;
  const again = asked !== undefined && asked.before === checkedAt;
  const wait = again ? `again-${asked.turn}` : first ? "first" : undefined;
  const waiting = wait !== undefined && wait !== expired;

  // Never restarts the clock below, even if the caller passes a new function every render.
  const poll = useEffectEvent(() => void refresh());

  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(() => poll(), AI_POLL_MS);
    const stop = setTimeout(() => setExpired(wait), AI_WAIT_MS);
    return () => {
      clearInterval(timer);
      clearTimeout(stop);
    };
  }, [waiting, wait]);

  return {
    waiting,
    /** "Check again" was pressed and no new result came in time. */
    gaveUp: again && !waiting,
    ask: () =>
      setAsked((last) => ({ before: checkedAt, turn: (last?.turn ?? 0) + 1 })),
  };
}
