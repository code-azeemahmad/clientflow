/**
 * The one place that turns API statuses into labels, tones and icons (docs/design.md §5), and
 * the review actions staff may take on an item. `ITEM_MOVES` mirrors the API's
 * `STAFF_ITEM_MOVES` (apps/api/app/modules/requests/status.py): the API still decides, this
 * only hides buttons that would be refused.
 */
import {
  Ban,
  Check,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock,
  Eye,
  EyeOff,
  FilePen,
  Inbox,
  LoaderCircle,
  Minus,
  Send,
  ShieldAlert,
  TriangleAlert,
  X,
  type LucideIcon,
} from "lucide-react";

import type {
  AiCheckOut,
  EmailOut,
  PortalUpload,
  RequestItemOut,
  RequestOut,
  UploadOut,
} from "@/lib/api/generated";

export type ItemStatus = RequestItemOut["status"];
export type RequestStatus = RequestOut["status"];
export type Tone =
  "muted" | "info" | "success" | "danger" | "warning" | "brand";

export type StatusView = {
  label: string;
  tone: Tone;
  icon: LucideIcon;
  spin?: boolean;
};

export const ITEM_STATUS: Record<ItemStatus, StatusView> = {
  missing: { label: "Waiting", tone: "muted", icon: Clock },
  received: { label: "To review", tone: "info", icon: Inbox },
  accepted: { label: "Accepted", tone: "success", icon: Check },
  rejected: { label: "Needs replacing", tone: "danger", icon: X },
  na_proposed: {
    label: "Client doesn't have it",
    tone: "warning",
    icon: Minus,
  },
  not_applicable: { label: "Not needed", tone: "warning", icon: Minus },
};

export const REQUEST_STATUS: Record<RequestStatus, StatusView> = {
  draft: { label: "Draft", tone: "muted", icon: FilePen },
  sent: { label: "Sent", tone: "brand", icon: Send },
  in_progress: { label: "In progress", tone: "info", icon: Clock },
  complete: { label: "Complete", tone: "success", icon: CircleCheck },
  cancelled: { label: "Cancelled", tone: "muted", icon: Ban },
};

/** A file as staff see it. */
export const UPLOAD_STATUS: Record<UploadOut["status"], StatusView> = {
  pending_upload: { label: "Not finished", tone: "muted", icon: Clock },
  scanning: {
    label: "Checking…",
    tone: "info",
    icon: LoaderCircle,
    spin: true,
  },
  clean: { label: "Safe to open", tone: "success", icon: Check },
  infected: { label: "Blocked: malware", tone: "danger", icon: ShieldAlert },
  rejected_type: { label: "Not a valid file", tone: "danger", icon: X },
};

/** What the AI check says about a file. Advice for staff: it never accepts anything. */
export const AI_NOT_CHECKED: StatusView = {
  label: "Not checked",
  tone: "muted",
  icon: CircleDashed,
};
export const AI_CHECKING: StatusView = {
  label: "Checking…",
  tone: "info",
  icon: LoaderCircle,
  spin: true,
};
export const AI_DECISION: Record<AiCheckOut["decision"], StatusView> = {
  verified: { label: "Verified", tone: "success", icon: CircleCheck },
  mismatch: { label: "Check this", tone: "warning", icon: TriangleAlert },
  needs_review: { label: "Needs review", tone: "info", icon: Eye },
  unreadable: { label: "Unreadable", tone: "warning", icon: EyeOff },
  error: AI_NOT_CHECKED,
};

/** An email to a client (the Outbox page). */
export const EMAIL_STATUS: Record<EmailOut["status"], StatusView> = {
  queued: { label: "Waiting to send", tone: "muted", icon: Clock },
  sent: { label: "Sent", tone: "info", icon: Send },
  delivered: { label: "Delivered", tone: "success", icon: Check },
  bounced: { label: "Bounced", tone: "danger", icon: X },
  complained: { label: "Marked as spam", tone: "danger", icon: TriangleAlert },
  failed: { label: "Not sent", tone: "danger", icon: CircleAlert },
  suppressed: { label: "Held back", tone: "muted", icon: Ban },
};

/** An item as the client sees it: the practice's "To review" is simply "Sent" to them. */
export const PORTAL_ITEM_STATUS: Record<ItemStatus, StatusView> = {
  missing: { label: "Needed", tone: "muted", icon: Clock },
  received: { label: "Sent", tone: "info", icon: Send },
  accepted: { label: "Accepted", tone: "success", icon: CircleCheck },
  rejected: { label: "Please replace", tone: "danger", icon: X },
  na_proposed: { label: "You don't have it", tone: "warning", icon: Minus },
  not_applicable: { label: "Not needed", tone: "muted", icon: Minus },
};

/** A file as the client sees it in the portal. */
export const PORTAL_UPLOAD_STATE: Record<PortalUpload["state"], StatusView> = {
  uploading: { label: "Not finished", tone: "muted", icon: Clock },
  checking: {
    label: "Checking…",
    tone: "info",
    icon: LoaderCircle,
    spin: true,
  },
  looks_good: { label: "Looks good", tone: "success", icon: Check },
  warning: { label: "Check this", tone: "warning", icon: TriangleAlert },
  rejected_by_staff: { label: "Needs replacing", tone: "danger", icon: X },
  accepted: { label: "Accepted", tone: "success", icon: CircleCheck },
  file_rejected: {
    label: "We couldn't use this file",
    tone: "danger",
    icon: X,
  },
};

const OVERDUE: StatusView = {
  label: "Overdue",
  tone: "danger",
  icon: CircleAlert,
};

/** Overdue (derived by the API) wins over the stored status. */
export function requestStatusView(
  status: RequestStatus,
  overdue: boolean,
): StatusView {
  return overdue ? OVERDUE : REQUEST_STATUS[status];
}

const CLOSED: readonly RequestStatus[] = ["complete", "cancelled"];

/** Complete and cancelled requests can no longer change. */
export function isClosed(status: RequestStatus): boolean {
  return CLOSED.includes(status);
}

export type ReviewTarget =
  "accepted" | "rejected" | "not_applicable" | "missing";
export type NoteRule = "required" | "optional" | "none";

const ITEM_MOVES: Record<ReviewTarget, readonly ItemStatus[]> = {
  accepted: ["received"],
  rejected: ["received", "accepted"],
  not_applicable: ["missing", "na_proposed", "rejected"],
  missing: ["na_proposed", "not_applicable"],
};

export type ItemAction = {
  target: ReviewTarget;
  label: string;
  note: NoteRule;
};

const ACTIONS: readonly ItemAction[] = [
  { target: "accepted", label: "Accept", note: "none" },
  { target: "rejected", label: "Reject", note: "required" },
  { target: "not_applicable", label: "Mark not needed", note: "optional" },
  { target: "missing", label: "Ask again", note: "none" },
];

/** The review actions the API allows from `status`, in button order. */
export function itemActions(status: ItemStatus): ItemAction[] {
  return ACTIONS.filter((action) => ITEM_MOVES[action.target].includes(status));
}

/** "3 of 7" plus a whole percent (rounded down, as the dashboard). */
export function progressText(done: number, total: number): string {
  return `${done} of ${total}`;
}

export function progressPercent(done: number, total: number): number {
  return total === 0 ? 0 : Math.floor((done * 100) / total);
}
