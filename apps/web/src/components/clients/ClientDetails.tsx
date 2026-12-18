import { Card } from "@/components/ui/Card";
import type { ClientOut } from "@/lib/api/generated";

/** Phone, reference and notes, when any is set. */
export function ClientDetails({ client }: { client: ClientOut }) {
  const rows = [
    ["Phone", client.phone],
    ["Your reference", client.external_ref],
    ["Notes", client.notes],
  ] as const;
  if (rows.every(([, value]) => !value)) return null;
  return (
    <Card>
      <dl className="grid gap-3 text-sm sm:grid-cols-[10rem_1fr]">
        {rows.map(([label, value]) =>
          value ? (
            <div key={label} className="contents">
              <dt className="text-muted">{label}</dt>
              <dd className="whitespace-pre-line">{value}</dd>
            </div>
          ) : null,
        )}
      </dl>
    </Card>
  );
}
