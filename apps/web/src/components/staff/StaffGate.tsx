"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { useMeQuery } from "@/lib/api/generated";
import { errorMessage, problemOf, statusOf } from "@/lib/forms";

/**
 * The real sign-in check for staff pages (proxy.ts only looks for the cookie): `/auth/me`
 * answers 401 `mfa_required` before two-factor, and 401 when the session is gone. A 401 wins
 * over data kept from an earlier answer, so a session that ends hides the page at once.
 */
export function StaffGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { data, error, isLoading, refetch } = useMeQuery();
  const signedOut = statusOf(error) === 401;
  const mfaRequired = signedOut && problemOf(error)?.code === "mfa_required";

  useEffect(() => {
    if (!signedOut) return;
    const next = `${window.location.pathname}${window.location.search}`;
    router.replace(
      mfaRequired
        ? `/mfa?${new URLSearchParams({ step: "verify", next })}`
        : `/login?${new URLSearchParams({ notice: "expired", next })}`,
    );
  }, [signedOut, mfaRequired, router]);

  if (signedOut || isLoading) {
    return (
      <p role="status" className="p-8 text-sm text-muted">
        Loading…
      </p>
    );
  }
  if (data && !error) return children;
  return (
    <div className="mx-auto flex max-w-md flex-col gap-4 p-8">
      <Alert tone="danger">{errorMessage(error)}</Alert>
      <Button variant="secondary" onClick={() => void refetch()}>
        Try again
      </Button>
    </div>
  );
}
