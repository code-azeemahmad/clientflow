"use client";

import { Bell } from "lucide-react";
import Link from "next/link";

import { useUnreadCountQuery } from "@/lib/api/unreadCount";

const POLL_MS = 30_000; // FR-NOT-01
const MAX_SHOWN = 99;

/** Opens the notifications page and shows how many are unread. */
export function NotificationBell() {
  const { data: unread = 0 } = useUnreadCountQuery(undefined, {
    pollingInterval: POLL_MS,
    skipPollingIfUnfocused: true,
  });
  return (
    <Link
      href="/notifications"
      className="relative flex size-10 items-center justify-center rounded-control text-muted hover:bg-canvas"
    >
      <Bell aria-hidden className="size-4" />
      <span className="sr-only">
        {unread ? `Notifications, ${unread} unread` : "Notifications"}
      </span>
      {unread ? (
        <span
          aria-hidden
          className="absolute top-0.5 right-0.5 min-w-4 rounded-full bg-danger px-1 text-center text-xs leading-4 font-medium text-white"
        >
          {unread > MAX_SHOWN ? `${MAX_SHOWN}+` : unread}
        </span>
      ) : null}
    </Link>
  );
}
