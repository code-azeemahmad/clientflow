import type { Metadata } from "next";

import { LoginForm } from "@/components/auth/LoginForm";
import { firstParam, safeNext } from "@/lib/safeNext";

export const metadata: Metadata = { title: "Sign in · ClientFlow" };

const NOTICES = new Map([
  ["expired", "Your sign-in expired. Please sign in again."],
  ["signed_out", "You've signed out."],
]);

export default async function LoginPage({ searchParams }: PageProps<"/login">) {
  const params = await searchParams;
  const notice = NOTICES.get(firstParam(params.notice) ?? "");
  return <LoginForm next={safeNext(firstParam(params.next))} notice={notice} />;
}
