"use client";

import { ChevronDown, LogOut } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { useLogoutMutation, type MeResponse } from "@/lib/api/generated";
import { statusOf } from "@/lib/forms";

/** A disclosure (button + panel), closed by Escape, a click outside or focus leaving it. */
export function UserMenu({ me }: { me: MeResponse }) {
  const [logout, { isLoading }] = useLogoutMutation();
  const [open, setOpen] = useState(false);
  const [signOutFailed, setSignOutFailed] = useState(false);
  const panelId = useId();
  const container = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    const onClick = (event: MouseEvent) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  async function signOut() {
    setSignOutFailed(false);
    try {
      await logout().unwrap();
    } catch (error) {
      // 401: the session had already ended, so the user is signed out anyway. Anything
      // else may have left the session alive: say so rather than pretend.
      if (statusOf(error) !== 401) {
        setSignOutFailed(true);
        return;
      }
    }
    // A full page load on purpose: it wipes the signed-out user's cached data from memory,
    // which a client navigation would leave in the store (racing the staff gate).
    // `replace`, so Back cannot return to the signed-in page.
    window.location.replace("/login?notice=signed_out");
  }

  return (
    <div
      ref={container}
      className="relative"
      onBlur={(event) => {
        if (!container.current?.contains(event.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
        className="flex min-h-10 items-center gap-2 rounded-control px-3 text-sm hover:bg-canvas"
      >
        <span className="max-w-40 truncate font-medium">
          {me.user.full_name}
        </span>
        <ChevronDown aria-hidden className="size-4" />
      </button>
      {open ? (
        <div
          id={panelId}
          className="absolute right-0 z-10 mt-1 w-64 rounded-card border border-border bg-surface p-3 shadow-card"
        >
          <p className="truncate text-sm font-medium">{me.user.full_name}</p>
          <p className="truncate text-xs text-muted">{me.user.email}</p>
          <p className="mt-2 truncate text-xs text-muted">
            {me.firm.name} · {me.role === "owner" ? "Owner" : "Staff"}
          </p>
          <Link
            href="/settings"
            onClick={() => setOpen(false)}
            className="mt-3 flex min-h-10 w-full items-center rounded-control px-2 text-sm hover:bg-canvas"
          >
            Settings
          </Link>
          <button
            type="button"
            onClick={signOut}
            disabled={isLoading}
            className="flex min-h-10 w-full items-center gap-2 rounded-control px-2 text-sm hover:bg-canvas disabled:opacity-60"
          >
            <LogOut aria-hidden className="size-4" />
            Sign out
          </button>
          {signOutFailed ? (
            <div className="mt-2">
              <Alert tone="danger">
                We could not sign you out. Check your connection and try again.
              </Alert>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
