"use client";

import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { TextField } from "@/components/ui/TextField";
import { useAcceptInviteMutation } from "@/lib/api/generated";
import { acceptInviteSchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import {
  applyServerErrors,
  errorMessage,
  fieldErrorCode,
  statusOf,
  zodResolver,
} from "@/lib/forms";

import { useDropTokenFromUrl } from "./useDropTokenFromUrl";

type Values = z.infer<typeof acceptInviteSchema>;

const NO_SEATS =
  "This practice has no free seats right now. Ask whoever invited you to free one or upgrade.";

export function AcceptInviteForm({ token }: { token: string }) {
  useDropTokenFromUrl("/invite");
  const ensureCsrf = useEnsureCsrf();
  const [accept] = useAcceptInviteMutation();
  const [done, setDone] = useState(false);
  const [linkInvalid, setLinkInvalid] = useState(false);
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(acceptInviteSchema) });

  const onSubmit = handleSubmit(async ({ full_name, password }) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      await accept({
        acceptInviteRequest: { token, full_name, password },
      }).unwrap();
      setDone(true);
    } catch (error) {
      if (fieldErrorCode(error, "token")) {
        setLinkInvalid(true);
        return;
      }
      const status = statusOf(error);
      if (status === 402) setFormError(NO_SEATS);
      else if (status === 409)
        setFormError(errorMessage(error)); // the address has an account
      else
        setFormError(
          applyServerErrors(error, setError, ["full_name", "password"]),
        );
    }
  });

  if (done) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>You&apos;re in</PageHeading>
        <Alert tone="success">
          Your account is ready. Sign in, then set up two-factor sign-in.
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
        <PageHeading focus>This invitation has expired</PageHeading>
        <Alert tone="danger">
          This invitation is invalid, used, cancelled or expired. Ask the
          practice to invite you again.
        </Alert>
      </div>
    );
  }
  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <PageHeading>Join your team on ClientFlow</PageHeading>
      <p className="text-sm text-muted">
        Create your account to accept the invitation.
      </p>
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="Your name"
        autoComplete="name"
        error={errors.full_name?.message}
        {...register("full_name")}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="new-password"
        hint="At least 12 characters."
        error={errors.password?.message}
        {...register("password")}
      />
      <TextField
        label="Confirm password"
        type="password"
        autoComplete="new-password"
        error={errors.confirm?.message}
        {...register("confirm")}
      />
      <Button type="submit" loading={isSubmitting}>
        Create account
      </Button>
    </form>
  );
}
