"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { ProgressBar } from "@/components/ui/ProgressBar";
import {
  api,
  useGetPortalRequestQuery,
  usePortalLogoutMutation,
  type PortalView,
} from "@/lib/api/generated";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { formatDay } from "@/lib/format";
import { errorMessage, statusOf } from "@/lib/forms";
import {
  groupItems,
  isChecking,
  isOpen,
  uploadChanges,
} from "@/lib/portal/view";
import { useAppSelector } from "@/store";

import { PortalItemCard } from "./PortalItemCard";
import { PortalNotice } from "./PortalNotice";
import { PortalStatus } from "./PortalStatus";

const CHECKING_POLL_MS = 5_000;
const selectView = api.endpoints.getPortalRequest.select();

/** The client's request (docs/design.md §7). `staffPath`: where closing a preview goes. */
export function PortalRequest({ staffPath }: { staffPath?: string }) {
  const router = useRouter();
  const ensureCsrf = useEnsureCsrf();
  const checking = useAppSelector((state) =>
    isChecking(selectView(state).data),
  );
  const { data, error } = useGetPortalRequestQuery(undefined, {
    pollingInterval: checking ? CHECKING_POLL_MS : 0,
    skipPollingIfUnfocused: true,
  });
  const [logout, { isLoading: leaving }] = usePortalLogoutMutation();
  const [signedOut, setSignedOut] = useState(false);
  const [leaveError, setLeaveError] = useState<string>();
  const [heard, setHeard] = useState<{ view?: PortalView; text: string }>({
    text: "",
  });
  // Compared while rendering, so the live region changes together with the cards.
  if (data && data !== heard.view) {
    const text = heard.view ? uploadChanges(heard.view, data) : "";
    setHeard({ view: data, text: text || heard.text });
  }

  if (signedOut) return <PortalNotice kind="signed_out" />;
  if (statusOf(error) === 401) return <PortalNotice kind="expired" />;
  if (!data)
    return error ? (
      <Alert tone="danger">{errorMessage(error)}</Alert>
    ) : (
      <p className="text-muted">Loading…</p>
    );

  const { firm, request, items, is_preview: isPreview } = data;
  const { toSend, sent, done } = groupItems(items);
  const open = isOpen(data);

  async function leave() {
    setLeaveError(undefined);
    try {
      await ensureCsrf();
      await logout().unwrap();
    } catch (logoutError) {
      // 401: the session is already over, which is what was asked for.
      if (statusOf(logoutError) !== 401) {
        setLeaveError(errorMessage(logoutError));
        return;
      }
    }
    if (isPreview) router.replace(staffPath ?? "/dashboard");
    else setSignedOut(true);
  }

  const card = (item: (typeof items)[number]) => (
    <PortalItemCard
      key={item.id}
      item={item}
      open={open}
      isDemo={firm.is_demo}
    />
  );

  const heading = (text: string, count: number) =>
    count
      ? [
          <h2 key={text} className="text-xl font-semibold">
            {text}
          </h2>,
        ]
      : [];

  return (
    <div className="flex flex-col gap-6">
      {isPreview ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-info/30 bg-surface p-3">
          <p>
            <strong>Preview.</strong> This is what your client sees. Nothing can
            be sent from here.
          </p>
          <Button
            size="touch"
            variant="secondary"
            loading={leaving}
            onClick={() => void leave()}
          >
            Close preview
          </Button>
        </div>
      ) : null}
      {/* Every practice: the AI check sends files to Google's free tier (docs/security.md §7). */}
      <Alert tone="warning">
        This is a demonstration site. Please use made-up documents only, never
        real ones.
      </Alert>

      <header className="flex flex-col gap-3">
        <p className="text-muted">{firm.name}</p>
        <PageHeading>{request.title}</PageHeading>
        <p>
          {request.status === "complete" ? "Was due" : "Please send by"}{" "}
          <strong>{formatDay(request.due_date)}</strong>
        </p>
        <ProgressBar
          label="Documents sent"
          done={items.length - toSend.length}
          total={items.length}
        />
      </header>
      <p aria-live="polite" className="sr-only">
        {heard.text}
      </p>

      <PortalStatus
        firmName={firm.name}
        status={request.status}
        toSend={toSend}
      />

      {/* One keyed array: a card that changes group is moved, not remounted, so a file still
          being sent for it carries on. */}
      <div className="flex flex-col gap-4">
        {[
          ...heading("Still needed", toSend.length),
          ...toSend.map(card),
          ...heading("Sent", sent.length),
          ...sent.map(card),
        ]}
      </div>
      {done.length ? (
        <details className="rounded-card border border-border bg-surface p-4">
          <summary className="min-h-11 cursor-pointer content-center font-medium">
            Done ({done.length})
          </summary>
          <div className="mt-3 flex flex-col gap-4">{done.map(card)}</div>
        </details>
      ) : null}

      {open && toSend[0] ? (
        <div className="sticky bottom-0 -mx-4 border-t border-border bg-surface p-3 sm:hidden">
          <a
            href={`#item-${toSend[0].id}`}
            className="flex min-h-11 items-center justify-center rounded-control bg-brand px-4 font-medium text-white"
          >
            {toSend.length} still needed: go to the next one
          </a>
        </div>
      ) : null}

      {leaveError ? <Alert tone="danger">{leaveError}</Alert> : null}
      {isPreview ? null : (
        <footer className="border-t border-border pt-4">
          <Button
            size="touch"
            variant="ghost"
            loading={leaving}
            onClick={() => void leave()}
          >
            Sign out on this device
          </Button>
        </footer>
      )}
    </div>
  );
}
