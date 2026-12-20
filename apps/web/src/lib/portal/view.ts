/** What the portal page shows, derived from `GET /portal/request`. Pure functions. */
import type { PortalItem, PortalUpload, PortalView } from "@/lib/api/generated";
import { PORTAL_UPLOAD_STATE } from "@/lib/status";

const DONE: readonly PortalItem["status"][] = ["accepted", "not_applicable"];
const TO_SEND: readonly PortalItem["status"][] = ["missing", "rejected"];
/** Files that count against a one-file item (the API's LIVE_UPLOADS). */
const DEAD: readonly PortalUpload["state"][] = ["file_rejected"];

export type Groups = {
  toSend: PortalItem[];
  sent: PortalItem[]; // with the practice: received, or "I don't have this"
  done: PortalItem[];
};

/** Outstanding first, then sent, then done; the checklist's order inside each. */
export function groupItems(items: readonly PortalItem[]): Groups {
  return {
    toSend: items.filter((item) => TO_SEND.includes(item.status)),
    sent: items.filter(
      (item) => !TO_SEND.includes(item.status) && !DONE.includes(item.status),
    ),
    done: items.filter((item) => DONE.includes(item.status)),
  };
}

/** The request still takes files: sent or in progress, and not a staff preview. */
export function isOpen(view: PortalView): boolean {
  return (
    !view.is_preview &&
    (view.request.status === "sent" || view.request.status === "in_progress")
  );
}

/** Mirrors the API's `check_item_takes_upload`; the API still decides. */
export function takesFile(item: PortalItem): boolean {
  if (DONE.includes(item.status)) return false;
  if (item.allow_multiple || item.status === "rejected") return true;
  return item.uploads.every((upload) => DEAD.includes(upload.state));
}

export function isChecking(view: PortalView | undefined): boolean {
  return Boolean(
    view?.items.some((item) =>
      item.uploads.some((upload) => upload.state === "checking"),
    ),
  );
}

/** What a screen reader should hear: each file whose state changed between two answers. */
export function uploadChanges(before: PortalView, after: PortalView): string {
  const states = new Map(
    before.items.flatMap((item) =>
      item.uploads.map((upload) => [upload.id, upload.state] as const),
    ),
  );
  return after.items
    .flatMap((item) => item.uploads)
    .filter(
      (upload) =>
        upload.state !== "uploading" && states.get(upload.id) !== upload.state,
    )
    .map(
      (upload) =>
        `${upload.filename}: ${PORTAL_UPLOAD_STATE[upload.state].label}${upload.warning ? `. ${upload.warning}` : ""}`,
    )
    .join(". ");
}
