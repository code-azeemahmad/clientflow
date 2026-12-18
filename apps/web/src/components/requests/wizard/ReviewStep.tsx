"use client";

import { useFormContext } from "react-hook-form";

import {
  useGetClientQuery,
  useListMembersQuery,
  useListTemplatesQuery,
} from "@/lib/api/generated";
import { formatDay } from "@/lib/format";
import type { WizardValues } from "@/lib/requests/wizard";

/** Everything the request will be created with. */
export function ReviewStep() {
  const { getValues } = useFormContext<WizardValues>();
  const values = getValues();
  const client = useGetClientQuery({ clientId: values.client_id });
  const templates = useListTemplatesQuery({ archived: false });
  const members = useListMembersQuery();
  const template = templates.data?.items.find(
    (t) => t.id === values.template_id,
  );
  const assignee = members.data?.items.find(
    (m) => m.user_id === values.assigned_user_id,
  );

  const checklist =
    values.source === "template"
      ? `${template?.name ?? "Template"} (${template?.item_count ?? "?"} items)`
      : `${values.items.length} items of your own`;
  const rows: [string, string][] = [
    ["Client", client.data?.client.display_name ?? "…"],
    ["Checklist", checklist],
    ["Title", values.title],
    ["Due", formatDay(values.due_date)],
    [
      "Period",
      values.period_start
        ? `${formatDay(values.period_start)}${values.period_end ? ` – ${formatDay(values.period_end)}` : ""}`
        : "—",
    ],
    ["Assigned to", assignee?.full_name ?? "Nobody"],
    [
      "Reminders",
      values.reminders_enabled ? `Every ${values.interval_days} days` : "Off",
    ],
  ];
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">Check and create</h2>
      <dl className="grid gap-2 text-sm sm:grid-cols-[10rem_1fr]">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted">{label}</dt>
            <dd className="font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-xs text-muted">
        The request is saved as a draft. You can still edit it before it is
        sent.
      </p>
    </section>
  );
}
