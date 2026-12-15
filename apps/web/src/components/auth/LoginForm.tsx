"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { useLoginMutation } from "@/lib/api/generated";
import { loginSchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { applyServerErrors, statusOf, zodResolver } from "@/lib/forms";

type Values = z.infer<typeof loginSchema>;

// Every refusal is the same 401 (wrong password, unknown address, locked, unverified).
const REFUSED =
  "Those details didn't work. Check your email and password, or reset your password. " +
  "If you've just signed up, verify your email first.";

export function LoginForm({ next, notice }: { next: string; notice?: string }) {
  const router = useRouter();
  const ensureCsrf = useEnsureCsrf();
  const [login] = useLoginMutation();
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(loginSchema) });

  const onSubmit = handleSubmit(async (values) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      const result = await login({ loginRequest: values }).unwrap();
      const step = result.mfa_enrolled ? "verify" : "enroll";
      router.replace(`/mfa?${new URLSearchParams({ step, next })}`);
    } catch (error) {
      setFormError(
        statusOf(error) === 401
          ? REFUSED
          : applyServerErrors(error, setError, ["email", "password"]),
      );
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">Sign in</h1>
      {notice ? <Alert tone="info">{notice}</Alert> : null}
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="Email"
        type="email"
        autoComplete="username"
        error={errors.email?.message}
        {...register("email")}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="current-password"
        error={errors.password?.message}
        {...register("password")}
      />
      <Button type="submit" loading={isSubmitting}>
        Sign in
      </Button>
      <div className="flex justify-between text-sm">
        <Link
          href="/reset"
          className="text-brand underline-offset-2 hover:underline"
        >
          Forgot your password?
        </Link>
        <Link
          href="/signup"
          className="text-brand underline-offset-2 hover:underline"
        >
          Create an account
        </Link>
      </div>
    </form>
  );
}
