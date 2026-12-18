"use client";

import Link from "next/link";

import {
  useListNotificationsQuery,
  useMarkReadMutation,
} from "@/lib/api/generated";
import { formatDate } from "@/lib/format";
import { safeNext } from "@/lib/safeNext";

/** One page of notifications. Titles hold client-chosen names: always rendered as text. */
export function NotificationRows({
  cursor,
  unreadOnly,
  onRead,
}: {
  cursor: string | null;
  unreadOnly: boolean;
  onRead: () => void;
}) {
  const { data } = useListNotificationsQuery({ unread: unreadOnly, cursor });
  const [markRead] = useMarkReadMutation();

  return data?.items.map((item) => {
    const unread = item.read_at === null;
    const read = () => {
      if (!unread) return;
      void markRead({ markRead: { ids: [item.id] } });
      onRead();
    };
    const title = (
      <span className={unread ? "font-semibold" : ""}>
        {unread ? <span className="sr-only">Unread: </span> : null}
        {item.title}
      </span>
    );
    return (
      <li
        key={item.id}
        className={`flex flex-wrap items-baseline justify-between gap-2 border-l-4 p-3 ${unread ? "border-brand" : "border-transparent"}`}
      >
        {item.link_path ? (
          <Link
            href={safeNext(item.link_path)}
            onClick={read}
            className="min-w-0 break-words hover:underline"
          >
            {title}
          </Link>
        ) : (
          title
        )}
        <time dateTime={item.created_at} className="text-xs text-muted">
          {formatDate(item.created_at)}
        </time>
      </li>
    );
  });
}
