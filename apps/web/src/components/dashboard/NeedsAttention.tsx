"use client";

import { Alert } from "@/components/ui/Alert";
import { EmptyState } from "@/components/ui/Card";
import { RequestTable } from "@/components/requests/RequestTable";
import { useListRequestsQuery } from "@/lib/api/generated";
import { addDays, todayIn } from "@/lib/format";
import { errorMessage } from "@/lib/forms";

const SHOWN = 10;
const WINDOW_DAYS = 7;

/**
 * Sent and in-progress requests due within a week (overdue ones included), soonest first.
 * The list endpoint takes one status, so this asks twice and merges.
 */
export function NeedsAttention({ timeZone }: { timeZone: string }) {
  const dueBefore = addDays(todayIn(timeZone), WINDOW_DAYS);
  const sent = useListRequestsQuery({
    status: "sent",
    dueBefore,
    limit: SHOWN,
  });
  const active = useListRequestsQuery({
    status: "in_progress",
    dueBefore,
    limit: SHOWN,
  });

  const error = sent.error ?? active.error;
  const rows = [...(sent.data?.items ?? []), ...(active.data?.items ?? [])]
    .sort(
      (a, b) =>
        a.due_date.localeCompare(b.due_date) || a.id.localeCompare(b.id),
    )
    .slice(0, SHOWN);

  return (
    <section
      aria-labelledby="attention-heading"
      className="flex flex-col gap-3"
    >
      <h2 id="attention-heading" className="text-lg font-semibold">
        Needs attention
      </h2>
      {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
      {sent.isLoading || active.isLoading ? (
        <p className="text-sm text-muted">Loading…</p>
      ) : rows.length === 0 && !error ? (
        <EmptyState>Nothing is overdue or due this week.</EmptyState>
      ) : (
        <RequestTable rows={rows} showClient />
      )}
    </section>
  );
}
