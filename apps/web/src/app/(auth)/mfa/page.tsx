import type { Metadata } from "next";

import { MfaFlow } from "@/components/auth/MfaFlow";
import { firstParam, safeNext } from "@/lib/safeNext";

export const metadata: Metadata = { title: "Two-factor sign-in · ClientFlow" };

export default async function MfaPage({ searchParams }: PageProps<"/mfa">) {
  const params = await searchParams;
  const step = firstParam(params.step) === "enroll" ? "enroll" : "verify";
  return <MfaFlow step={step} next={safeNext(firstParam(params.next))} />;
}
