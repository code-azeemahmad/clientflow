import { PortalRequest } from "@/components/portal/PortalRequest";
import { isUuid } from "@/lib/ids";
import { firstParam } from "@/lib/safeNext";

/** "Open as client": `?request=` is only where "Close preview" goes back to. */
export default async function PortalPreviewPage({
  searchParams,
}: PageProps<"/p/preview">) {
  const requestId = firstParam((await searchParams).request);
  return (
    <PortalRequest
      staffPath={
        requestId && isUuid(requestId) ? `/requests/${requestId}` : undefined
      }
    />
  );
}
