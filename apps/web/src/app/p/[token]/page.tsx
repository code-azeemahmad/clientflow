import { OpenRequest } from "@/components/portal/OpenRequest";
import { PortalNotice } from "@/components/portal/PortalNotice";
import { TOKEN_PATTERN } from "@/lib/auth/schemas";

/** The link from the practice. Opening it changes nothing: only the button starts a session. */
export default async function PortalLinkPage({
  params,
}: PageProps<"/p/[token]">) {
  const { token } = await params;
  if (!TOKEN_PATTERN.test(token)) return <PortalNotice kind="bad_link" />;
  return <OpenRequest token={token} />;
}
