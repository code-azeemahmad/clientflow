"use client";

import { useAppSelector } from "@/store";

const ITEM_WRITES = new Set(["updateItem", "deleteItem", "addItem"]);

/**
 * True while any item write of this tab is in flight. Positions are indexes: a second move
 * started from a stale index would land in the wrong place, so rows wait for each other.
 */
export function useItemWritePending(): boolean {
  return useAppSelector((state) =>
    Object.values(state.api.mutations).some(
      (mutation) =>
        mutation?.status === "pending" &&
        ITEM_WRITES.has(mutation.endpointName ?? ""),
    ),
  );
}
