"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { TextField } from "@/components/ui/TextField";
import { useResetPasswordMutation } from "@/lib/api/generated";
import { resetSchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { applyServerErrors, fieldErrorCode, zodResolver } from "@/lib/forms";

import { ForgotPasswordForm } from "./ForgotPasswordForm";
import { useDropTokenFromUrl } from "./useDropTokenFromUrl";

type Values = z.infer<typeof resetSchema>;

export function ResetPasswordForm({ token }: { token: string }) {
  useDropTokenFromUrl("/reset");
  const ensureCsrf = useEnsureCsrf();
  const [reset] = useResetPasswordMutation();
  const [done, setDone] = useState(false);
  const [linkInvalid, setLinkInvalid] = useState(false);
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(resetSchema) });

  const onSubmit = handleSubmit(async ({ new_password }) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      await reset({ resetPasswordRequest: { token, new_password } }).unwrap();
      setDone(true);
    } catch (error) {
      if (fieldErrorCode(error, "token")) {
        setLinkInvalid(true);
        return;
      }
      setFormError(applyServerErrors(error, setError, ["new_password"]));
    }
  });

  if (linkInvalid) return <ForgotPasswordForm linkExpired />;
  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>Password changed</PageHeading>
        <Alert tone="success">
          You&apos;ve been signed out everywhere. Sign in with your new
          password; two-factor sign-in stays on.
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
  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <PageHeading>Choose a new password</PageHeading>
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="New password"
        type="password"
        autoComplete="new-password"
        hint="At least 12 characters."
        error={errors.new_password?.message}
        {...register("new_password")}
      />
      <TextField
        label="Confirm new password"
        type="password"
        autoComplete="new-password"
        error={errors.confirm?.message}
        {...register("confirm")}
      />
      <Button type="submit" loading={isSubmitting}>
        Change password
      </Button>
    </form>
  );
}
