"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { NAV_ITEMS, isActive } from "./nav";

/** 240 px with labels from `lg`; icons only below (docs/design.md §4). */
export function Sidebar() {
  const pathname = usePathname();
  return (
    <nav
      aria-label="Main"
      className="flex w-16 shrink-0 flex-col gap-1 border-r border-border bg-surface p-2 lg:w-60 lg:p-3"
    >
      <Link
        href="/dashboard"
        className="mb-4 flex h-10 items-center justify-center px-2 font-semibold tracking-tight lg:justify-start"
      >
        <span className="lg:hidden" aria-hidden>
          CF
        </span>
        <span className="sr-only lg:not-sr-only">ClientFlow</span>
      </Link>
      {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
        const active = isActive(pathname, href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? "page" : undefined}
            title={label}
            className={`flex min-h-10 items-center justify-center gap-3 rounded-control px-3 text-sm lg:justify-start ${
              active
                ? "bg-brand-soft font-medium text-ink"
                : "text-muted hover:bg-canvas hover:text-ink"
            }`}
          >
            <Icon aria-hidden className="size-4 shrink-0" />
            <span className="sr-only lg:not-sr-only">{label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
