"use client";

import { Bell } from "lucide-react";
import type { ReactNode } from "react";

import { useMeQuery } from "@/lib/api/generated";

import { Sidebar } from "./Sidebar";
import { UserMenu } from "./UserMenu";

/** Sidebar, top bar and content (docs/design.md §4). Rendered inside StaffGate, so `me` is known. */
export function StaffShell({ children }: { children: ReactNode }) {
  const { data: me } = useMeQuery();
  if (!me) return null;
  return (
    <div className="flex min-h-screen flex-1">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-20 focus:rounded-control focus:bg-surface focus:p-2"
      >
        Skip to content
      </a>
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between gap-4 border-b border-border bg-surface px-4 lg:px-6">
          <p className="truncate text-sm font-medium text-muted">
            {me.firm.name}
          </p>
          <div className="flex items-center gap-2">
            {/* Placeholder until notifications exist (P5). */}
            <button
              type="button"
              disabled
              title="Notifications arrive in a later release"
              className="flex size-10 items-center justify-center rounded-control text-muted disabled:opacity-60"
            >
              <Bell aria-hidden className="size-4" />
              <span className="sr-only">Notifications (not available yet)</span>
            </button>
            <UserMenu me={me} />
          </div>
        </header>
        {me.is_demo ? (
          <p className="border-b border-warning/30 bg-surface px-4 py-2 text-sm text-warning lg:px-6">
            Demo workspace: synthetic data only, reset regularly.
          </p>
        ) : null}
        <main
          id="content"
          tabIndex={-1}
          className="mx-auto w-full max-w-[1280px] flex-1 p-4 lg:p-6"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
