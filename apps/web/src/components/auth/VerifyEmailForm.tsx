"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { TextField } from "@/components/ui/TextField";
import { useVerifyEmailMutation } from "@/lib/api/generated";
import { passwordOnlySchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { applyServerErrors, fieldErrorCode, zodResolver } from "@/lib/forms";

import { useDropTokenFromUrl } from "./useDropTokenFromUrl";

type Values = z.infer<typeof passwordOnlySchema>;

/** Posts only when the button is pressed: mail scanners open links and run scripts. */
export function VerifyEmailForm({ token }: { token: string }) {
  useDropTokenFromUrl("/verify-email");
  const ensureCsrf = useEnsureCsrf();
  const [verifyEmail] = useVerifyEmailMutation();
  const [done, setDone] = useState(false);
  const [linkInvalid, setLinkInvalid] = useState(false);
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(passwordOnlySchema) });

  const onSubmit = handleSubmit(async ({ password }) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      await verifyEmail({ verifyEmailRequest: { token, password } }).unwrap();
      setDone(true);
    } catch (error) {
      if (fieldErrorCode(error, "token")) {
        setLinkInvalid(true);
        return;
      }
      setFormError(applyServerErrors(error, setError, ["password"]));
    }
  });

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>Email verified</PageHeading>
        <Alert tone="success">
          Your address is confirmed. Sign in to set up two-factor sign-in.
        </Alert>
        <Link
          href="/login"
          className="text-sm text-brand underline-offset-2 hover:underline"
        >
          Sign in
        </Link>
      </div>
    );
  }
  if (linkInvalid) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>This link has expired</PageHeading>
        <Alert tone="danger">
          This verification link is invalid, used or expired. Sign up again with
          the same address to get a new one.
        </Alert>
        <Link
          href="/signup"
          className="text-sm text-brand underline-offset-2 hover:underline"
        >
          Get a new link
        </Link>
      </div>
    );
  }
  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <PageHeading>Verify your email</PageHeading>
      <p className="text-sm text-muted">
        Enter the password you chose to confirm it&apos;s you.
      </p>
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="Password"
        type="password"
        autoComplete="current-password"
        error={errors.password?.message}
        {...register("password")}
      />
      <Button type="submit" loading={isSubmitting}>
        Verify email
      </Button>
    </form>
  );
}
