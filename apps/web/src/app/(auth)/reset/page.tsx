import type { Metadata } from "next";

import { DropTokenFromUrl } from "@/components/auth/DropTokenFromUrl";
import { ForgotPasswordForm } from "@/components/auth/ForgotPasswordForm";
import { ResetPasswordForm } from "@/components/auth/ResetPasswordForm";
import { TOKEN_PATTERN } from "@/lib/auth/schemas";
import { firstParam } from "@/lib/safeNext";

// The page holds a single-use token: never prerender or cache it.
export const dynamic = "force-dynamic";

export const metadata: Metadata = { title: "Reset your password · ClientFlow" };

/** Without a token: ask for an email (the MFA-failures email links here). */
export default async function ResetPage({ searchParams }: PageProps<"/reset">) {
  const token = firstParam((await searchParams).token);
  if (token && TOKEN_PATTERN.test(token))
    return <ResetPasswordForm token={token} />;
  return (
    <>
      {token === undefined ? null : <DropTokenFromUrl cleanPath="/reset" />}
      <ForgotPasswordForm linkExpired={Boolean(token)} />
    </>
  );
}
