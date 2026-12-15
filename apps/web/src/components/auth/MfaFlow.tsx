"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import {
  useLogoutMutation,
  useMfaEnrollMutation,
  useMfaRecoverMutation,
  useMfaVerifyMutation,
  type MfaEnrollResponse,
} from "@/lib/api/generated";
import { manualEntryKey } from "@/lib/auth/otpauth";
import { errorMessage, problemOf, statusOf } from "@/lib/forms";

import { CodeForm } from "./CodeForm";
import { RecoveryCodes } from "./RecoveryCodes";

export type MfaStep = "enroll" | "verify";

// What the API sends; anything else is not shown.
const QR_PREFIX = "data:image/svg+xml";
type Mode = MfaStep | "recover";

/**
 * The second sign-in step. The login response says whether the user has enrolled, but the
 * API decides: a 409 means the other step applies, so switch to it.
 */
export function MfaFlow({ step, next }: { step: MfaStep; next: string }) {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>(step);
  const [notice, setNotice] = useState<string>();
  const [enrolment, setEnrolment] = useState<MfaEnrollResponse>();
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>();
  const [enroll, enrolState] = useMfaEnrollMutation();
  const [verify] = useMfaVerifyMutation();
  const [recover] = useMfaRecoverMutation();
  const [logout] = useLogoutMutation();

  const finish = () => router.replace(next);

  /** A pre-MFA session ends after 15 minutes, or was signed out elsewhere. */
  function signInAgain(error: unknown): boolean {
    if (statusOf(error) !== 401) return false;
    router.replace(
      `/login?${new URLSearchParams({ notice: "expired", next })}`,
    );
    return true;
  }

  function onConflict(error: unknown, other: Mode): boolean {
    if (statusOf(error) !== 409) return signInAgain(error);
    setNotice(problemOf(error)?.detail);
    setMode(other);
    return true;
  }

  async function startEnrolment() {
    setNotice(undefined);
    try {
      setEnrolment(await enroll().unwrap());
    } catch (error) {
      if (!onConflict(error, "verify")) setNotice(errorMessage(error));
    }
  }

  async function verifyCode(code: string) {
    const result = await verify({ mfaCodeRequest: { code } }).unwrap();
    if (result.recovery_codes) setRecoveryCodes(result.recovery_codes);
    else finish();
  }

  async function signOut() {
    setNotice(undefined);
    try {
      await logout().unwrap();
    } catch (error) {
      // 401: the session had already ended. Anything else may have left it alive.
      if (statusOf(error) !== 401) {
        setNotice(
          "We could not sign you out. Check your connection and try again.",
        );
        return;
      }
    }
    router.replace("/login?notice=signed_out");
  }

  if (recoveryCodes)
    return <RecoveryCodes codes={recoveryCodes} onDone={finish} />;

  return (
    <div className="flex flex-col gap-4">
      <PageHeading key={mode} focus={mode !== step}>
        {mode === "enroll" ? "Set up two-factor sign-in" : "Two-factor sign-in"}
      </PageHeading>
      {notice ? <Alert tone="info">{notice}</Alert> : null}

      {mode === "enroll" && !enrolment ? (
        <>
          <p className="text-sm text-muted">
            ClientFlow asks for a code from an authenticator app (such as Google
            Authenticator, 1Password or Microsoft Authenticator) each time you
            sign in.
          </p>
          <Button onClick={startEnrolment} loading={enrolState.isLoading}>
            Show my QR code
          </Button>
        </>
      ) : null}

      {mode === "enroll" && enrolment ? (
        <CodeForm
          label="6-digit code"
          hint="Enter the code your app shows for ClientFlow."
          submitLabel="Turn on two-factor sign-in"
          onCode={verifyCode}
          onError={(error) => onConflict(error, "verify")}
        >
          <p className="text-sm text-muted">
            Scan this code with your authenticator app.
          </p>
          {/* A data: URI from the API; next/image adds nothing for it. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={
              enrolment.qr_svg.startsWith(QR_PREFIX)
                ? enrolment.qr_svg
                : undefined
            }
            alt="QR code to add ClientFlow to your authenticator app"
            className="mx-auto size-48 rounded-control border border-border bg-white p-2"
          />
          <p className="text-xs text-muted">
            Can&apos;t scan it? Enter this key instead:{" "}
            <span className="font-mono text-ink">
              {manualEntryKey(enrolment.otpauth_uri)}
            </span>
          </p>
        </CodeForm>
      ) : null}

      {mode === "verify" ? (
        <CodeForm
          label="6-digit code"
          hint="Open your authenticator app and enter the code for ClientFlow."
          submitLabel="Continue"
          onCode={verifyCode}
          onError={(error) => onConflict(error, "enroll")}
        />
      ) : null}

      {mode === "recover" ? (
        <CodeForm
          label="Recovery code"
          hint="One of the codes you saved when you set up two-factor sign-in. Each works once."
          submitLabel="Continue"
          recovery
          onCode={async (code) => {
            await recover({ mfaCodeRequest: { code } }).unwrap();
            finish();
          }}
          onError={(error) => onConflict(error, "enroll")}
        />
      ) : null}

      <div className="flex flex-wrap justify-between gap-2 text-sm">
        {mode === "verify" ? (
          <button
            type="button"
            className="text-brand underline-offset-2 hover:underline"
            onClick={() => setMode("recover")}
          >
            Use a recovery code
          </button>
        ) : null}
        {mode === "recover" ? (
          <button
            type="button"
            className="text-brand underline-offset-2 hover:underline"
            onClick={() => setMode("verify")}
          >
            Use my authenticator app
          </button>
        ) : null}
        <button
          type="button"
          className="text-muted underline-offset-2 hover:underline"
          onClick={signOut}
        >
          Sign out
        </button>
      </div>
    </div>
  );
}
