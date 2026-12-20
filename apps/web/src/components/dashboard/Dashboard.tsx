"use client";

import Link from "next/link";

import { Alert } from "@/components/ui/Alert";
import { PageHeading } from "@/components/ui/PageHeading";
import { useGetSummaryQuery, useMeQuery } from "@/lib/api/generated";
import { errorMessage } from "@/lib/forms";

import { NeedsAttention } from "./NeedsAttention";
import { StatCard } from "./StatCard";

/** Counts (cached ≤ 30 s by the API) and the requests that need chasing this week. */
export function Dashboard() {
  const { data: me } = useMeQuery();
  const { data: summary, error, isLoading } = useGetSummaryQuery();

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <PageHeading>Dashboard</PageHeading>
          {summary ? (
            <p className="mt-1 text-sm text-muted">
              {summary.open === 1
                ? "1 open request"
                : `${summary.open} open requests`}{" "}
              (drafts included)
            </p>
          ) : null}
        </div>
        <Link
          href="/requests/new"
          className="inline-flex min-h-10 items-center rounded-control bg-brand px-4 text-sm font-medium text-white hover:bg-brand/90"
        >
          New request
        </Link>
      </div>

      {isLoading ? <p className="text-sm text-muted">Loading…</p> : null}
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {summary ? (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="Overdue"
            value={summary.overdue}
            tone={summary.overdue > 0 ? "danger" : "muted"}
            hint="Sent requests past their due date"
          />
          <StatCard
            label="Due in 7 days"
            value={summary.due_7d}
            tone={summary.due_7d > 0 ? "warning" : "muted"}
            hint="Due today or this week"
          />
          <StatCard
            label="Awaiting review"
            href="/review"
            value={summary.awaiting_review}
            tone={summary.awaiting_review > 0 ? "info" : "muted"}
            hint="Documents in, or items the client doesn't have"
          />
          <StatCard
            label="Completion"
            value={
              summary.completion_pct === null
                ? "—"
                : `${summary.completion_pct}%`
            }
            tone="success"
            hint={
              summary.completion_pct === null
                ? "Nothing sent yet"
                : "Of documents in sent requests"
            }
          />
        </dl>
      ) : null}

      {me ? <NeedsAttention timeZone={me.firm.timezone} /> : null}
    </div>
  );
}
