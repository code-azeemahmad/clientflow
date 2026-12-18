import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { addDays, formatDay, todayIn } from "@/lib/format";
import {
  ITEM_STATUS,
  REQUEST_STATUS,
  isClosed,
  itemActions,
  progressPercent,
  requestStatusView,
  type ItemStatus,
  type ReviewTarget,
} from "@/lib/status";

const ITEM_STATUSES: ItemStatus[] = [
  "missing",
  "received",
  "accepted",
  "rejected",
  "not_applicable",
  "na_proposed",
];

/** STAFF_ITEM_MOVES from the API source: {target: [from, …]}. */
function apiItemMoves(): Record<string, string[]> {
  // Vitest runs from apps/web (pnpm test, make test-web) or from the repo root.
  const relative = "app/modules/requests/status.py";
  const candidates = [
    resolve(process.cwd(), "../api", relative),
    resolve(process.cwd(), "apps/api", relative),
  ];
  const path = candidates.find((candidate) => existsSync(candidate));
  if (!path) throw new Error(`status.py not found from ${process.cwd()}`);
  const source = readFileSync(path, "utf8");
  const block = /STAFF_ITEM_MOVES[^{]*\{([\s\S]*?)\n\}/.exec(source)?.[1];
  if (!block) throw new Error("STAFF_ITEM_MOVES not found in status.py");
  const moves: Record<string, string[]> = {};
  for (const match of block.matchAll(/"(\w+)": frozenset\(\{([^}]*)\}\)/g)) {
    const [, target = "", from = ""] = match;
    moves[target] = [...from.matchAll(/"(\w+)"/g)]
      .map((m) => m[1] ?? "")
      .sort();
  }
  return moves;
}

describe("item review actions", () => {
  it("offer exactly the moves the API allows", () => {
    const fromUi: Record<string, string[]> = {};
    for (const status of ITEM_STATUSES) {
      for (const action of itemActions(status)) {
        (fromUi[action.target] ??= []).push(status);
      }
    }
    for (const list of Object.values(fromUi)) list.sort();

    expect(fromUi).toEqual(apiItemMoves());
  });

  it.each<[ItemStatus, ReviewTarget[]]>([
    ["missing", ["not_applicable"]],
    ["received", ["accepted", "rejected"]],
    ["accepted", ["rejected"]],
    ["rejected", ["not_applicable"]],
    ["na_proposed", ["not_applicable", "missing"]],
    ["not_applicable", ["missing"]],
  ])("from %s: %j", (status, targets) => {
    expect(itemActions(status).map((action) => action.target)).toEqual(targets);
  });

  it("needs a note to reject, allows one for not needed, none otherwise", () => {
    const notes = Object.fromEntries(
      [...itemActions("received"), ...itemActions("na_proposed")].map((a) => [
        a.target,
        a.note,
      ]),
    );
    expect(notes).toEqual({
      accepted: "none",
      rejected: "required",
      not_applicable: "optional",
      missing: "none",
    });
  });
});

describe("status views", () => {
  it("label every item status as docs/design.md §5", () => {
    expect(
      Object.fromEntries(
        ITEM_STATUSES.map((status) => [status, ITEM_STATUS[status].label]),
      ),
    ).toEqual({
      missing: "Waiting",
      received: "To review",
      accepted: "Accepted",
      rejected: "Needs replacing",
      not_applicable: "Not needed",
      na_proposed: "Client doesn't have it",
    });
    expect(ITEM_STATUS.rejected.tone).toBe("danger");
    expect(ITEM_STATUS.received.tone).toBe("info");
  });

  it("show overdue over the stored request status", () => {
    expect(requestStatusView("sent", true).label).toBe("Overdue");
    expect(requestStatusView("sent", true).tone).toBe("danger");
    expect(requestStatusView("in_progress", false)).toBe(
      REQUEST_STATUS.in_progress,
    );
  });

  it("treat complete and cancelled as closed", () => {
    expect(isClosed("complete")).toBe(true);
    expect(isClosed("cancelled")).toBe(true);
    expect(isClosed("draft")).toBe(false);
    expect(isClosed("in_progress")).toBe(false);
  });

  it.each([
    [0, 0, 0],
    [2, 3, 66],
    [3, 3, 100],
  ])("progress %i of %i is %i%%", (done, total, percent) => {
    expect(progressPercent(done, total)).toBe(percent);
  });
});

describe("dates", () => {
  it("today follows the firm's time zone", () => {
    const now = new Date("2026-12-15T23:30:00Z");
    expect(todayIn("Europe/London", now)).toBe("2026-12-15");
    expect(todayIn("Pacific/Auckland", now)).toBe("2026-12-16");
    expect(todayIn("America/New_York", now)).toBe("2026-12-15");
  });

  it("adds days across months and years", () => {
    expect(addDays("2026-12-25", 14)).toBe("2027-01-08");
    expect(addDays("2026-03-28", 7)).toBe("2026-04-04");
  });

  it("formats a date-only value without shifting the day", () => {
    expect(formatDay("2026-04-14")).toBe("14 Apr 2026");
  });
});
