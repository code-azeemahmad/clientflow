import type { Metadata } from "next";

import { MissingLink } from "@/components/auth/MissingLink";
import { VerifyEmailForm } from "@/components/auth/VerifyEmailForm";
import { TOKEN_PATTERN } from "@/lib/auth/schemas";
import { firstParam } from "@/lib/safeNext";

// The page holds a single-use token: never prerender or cache it.
export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Verify your email · ClientFlow" };

export default async function VerifyEmailPage({
  searchParams,
}: PageProps<"/verify-email">) {
  const token = firstParam((await searchParams).token);
  if (!token || !TOKEN_PATTERN.test(token)) {
    return (
      <MissingLink
        title="Open the link from your email"
        cleanPath="/verify-email"
      >
        Use the verification link we emailed you. If you refreshed this page,
        open the link again.
      </MissingLink>
    );
  }
  return <VerifyEmailForm token={token} />;
}
