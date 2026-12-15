import type { Metadata } from "next";

import { AcceptInviteForm } from "@/components/auth/AcceptInviteForm";
import { MissingLink } from "@/components/auth/MissingLink";
import { TOKEN_PATTERN } from "@/lib/auth/schemas";

// The page holds a single-use token: never prerender or cache it.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Accept your invitation · ClientFlow",
};

export default async function InvitePage({
  params,
}: PageProps<"/invite/[token]">) {
  const { token } = await params;
  if (!TOKEN_PATTERN.test(token)) {
    return (
      <MissingLink title="Open the link from your email" cleanPath="/invite">
        This invitation link is not complete. Open it again from the email you
        received.
      </MissingLink>
    );
  }
  return <AcceptInviteForm token={token} />;
}
