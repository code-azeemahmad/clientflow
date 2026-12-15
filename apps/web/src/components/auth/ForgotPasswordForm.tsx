"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { TextField } from "@/components/ui/TextField";
import { useForgotPasswordMutation } from "@/lib/api/generated";
import { forgotSchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { applyServerErrors, zodResolver } from "@/lib/forms";

type Values = z.infer<typeof forgotSchema>;

export function ForgotPasswordForm({ linkExpired }: { linkExpired?: boolean }) {
  const ensureCsrf = useEnsureCsrf();
  const [forgot] = useForgotPasswordMutation();
  const [sentTo, setSentTo] = useState<string>();
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(forgotSchema) });

  const onSubmit = handleSubmit(async ({ email }) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      await forgot({ forgotPasswordRequest: { email } }).unwrap(); // 202 for any address
      setSentTo(email);
    } catch (error) {
      setFormError(applyServerErrors(error, setError, ["email"]));
    }
  });

  if (sentTo) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>Check your email</PageHeading>
        <p className="text-sm text-muted">
          If <strong className="text-ink">{sentTo}</strong> has a ClientFlow
          account, we&apos;ve sent it a link to choose a new password. The link
          works for 30 minutes.
        </p>
        <Link
          href="/login"
          className="text-sm text-brand underline-offset-2 hover:underline"
        >
          Back to sign in
        </Link>
      </div>
    );
  }
  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <PageHeading>Reset your password</PageHeading>
      {linkExpired ? (
        <Alert tone="danger">
          That reset link is invalid, used or expired. Ask for a new one.
        </Alert>
      ) : (
        <p className="text-sm text-muted">
          We&apos;ll email you a link to choose a new password.
        </p>
      )}
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="Email"
        type="email"
        autoComplete="email"
        error={errors.email?.message}
        {...register("email")}
      />
      <Button type="submit" loading={isSubmitting}>
        Send reset link
      </Button>
      <Link
        href="/login"
        className="text-sm text-brand underline-offset-2 hover:underline"
      >
        Back to sign in
      </Link>
    </form>
  );
}
