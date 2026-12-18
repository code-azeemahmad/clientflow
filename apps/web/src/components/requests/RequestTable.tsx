import Link from "next/link";

import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusPill } from "@/components/ui/StatusPill";
import type { RequestListItem, RequestSummary } from "@/lib/api/generated";
import { formatDay } from "@/lib/format";
import { requestStatusView } from "@/lib/status";

type Row = RequestSummary & { client?: RequestListItem["client"] };

/** Requests with status, due date and progress; the title links to the detail page. */
export function RequestTable({
  rows,
  showClient = false,
}: {
  rows: readonly Row[];
  showClient?: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-card border border-border bg-surface shadow-card">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-border text-xs text-muted">
          <tr>
            <th scope="col" className="px-4 py-2 font-medium">
              Request
            </th>
            {showClient ? (
              <th scope="col" className="px-4 py-2 font-medium">
                Client
              </th>
            ) : null}
            <th scope="col" className="px-4 py-2 font-medium">
              Status
            </th>
            <th scope="col" className="px-4 py-2 font-medium">
              Due
            </th>
            <th scope="col" className="px-4 py-2 font-medium">
              Progress
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} className="border-b border-border last:border-0">
              <td className="px-4 py-2">
                <Link
                  href={`/requests/${row.id}`}
                  className="font-medium text-brand hover:underline"
                >
                  {row.title}
                </Link>
              </td>
              {showClient && row.client ? (
                <td className="px-4 py-2">
                  <Link
                    href={`/clients/${row.client.id}`}
                    className="hover:underline"
                  >
                    {row.client.display_name}
                  </Link>
                </td>
              ) : null}
              <td className="px-4 py-2">
                <StatusPill view={requestStatusView(row.status, row.overdue)} />
              </td>
              <td className="px-4 py-2 whitespace-nowrap">
                {formatDay(row.due_date)}
              </td>
              <td className="px-4 py-2">
                <ProgressBar
                  done={row.progress.done}
                  total={row.progress.total}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
