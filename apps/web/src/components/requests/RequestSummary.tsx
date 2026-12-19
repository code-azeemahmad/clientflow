"use client";

import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ProgressBar } from "@/components/ui/ProgressBar";
import type { RequestOut } from "@/lib/api/generated";
import { formatDate, formatDay } from "@/lib/format";
import { EVERY_LABEL } from "@/lib/requests/recurrence";
import { describeReminders } from "@/lib/requests/reminders";

/** Due date, progress, assignee, reminders and period, with the edit button. */
export function RequestSummary({
  request,
  assigneeName,
  timeZone,
  onEdit,
}: {
  request: RequestOut;
  assigneeName: string;
  timeZone?: string;
  onEdit?: () => void;
}) {
  const period =
    request.period_start && request.period_end
      ? `${formatDay(request.period_start)} – ${formatDay(request.period_end)}`
      : request.period_start
        ? `From ${formatDay(request.period_start)}`
        : null;
  return (
    <Card className="flex flex-col gap-4">
      <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-muted">Due</dt>
          <dd className="font-medium">{formatDay(request.due_date)}</dd>
        </div>
        <div>
          <dt className="text-muted">Progress</dt>
          <dd>
            <ProgressBar
              done={request.progress.done}
              total={request.progress.total}
            />
          </dd>
        </div>
        <div>
          <dt className="text-muted">Assigned to</dt>
          <dd>{assigneeName}</dd>
        </div>
        <div>
          <dt className="text-muted">Reminders</dt>
          <dd>
            {describeReminders(request.reminders)}
            {request.sent_at ? (
              <span className="block text-muted">
                {request.reminder_count} sent
                {request.next_reminder_at
                  ? `, next on ${formatDate(request.next_reminder_at, timeZone)}`
                  : ""}
              </span>
            ) : null}
          </dd>
        </div>
        {request.recurrence ? (
          <div>
            <dt className="text-muted">Repeats</dt>
            <dd>
              {EVERY_LABEL[request.recurrence.every]}
              {request.recurrence.active ? "" : " (stopped)"}
            </dd>
          </div>
        ) : null}
        {period ? (
          <div>
            <dt className="text-muted">Period</dt>
            <dd>{period}</dd>
          </div>
        ) : null}
        <div>
          <dt className="text-muted">Created</dt>
          <dd>{formatDate(request.created_at)}</dd>
        </div>
      </dl>
      {onEdit ? (
        <div>
          <Button variant="secondary" onClick={onEdit}>
            Edit request
          </Button>
        </div>
      ) : null}
    </Card>
  );
}
