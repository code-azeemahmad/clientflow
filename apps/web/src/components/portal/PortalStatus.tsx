import { Alert } from "@/components/ui/Alert";
import type { PortalItem, PortalView } from "@/lib/api/generated";

/** Where the whole request stands, when there is something to say beyond the list. */
export function PortalStatus({
  firmName,
  status,
  toSend,
}: {
  firmName: string;
  status: PortalView["request"]["status"];
  toSend: PortalItem[];
}) {
  if (status === "complete")
    return (
      <Alert tone="success">
        <strong>All done.</strong> {firmName} has everything needed. Thank you!
      </Alert>
    );
  if (toSend.length === 0)
    return (
      <Alert tone="success">
        <strong>That&apos;s everything for now.</strong> {firmName} will look
        through it and let you know if anything needs replacing.
      </Alert>
    );
  if (toSend.every((item) => !item.required))
    return (
      <Alert tone="info">
        Everything required is in. What is left below is optional.
      </Alert>
    );
  return null;
}
