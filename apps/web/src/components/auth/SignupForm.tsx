"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { PageHeading } from "@/components/ui/PageHeading";
import { SelectField } from "@/components/ui/SelectField";
import { TextField } from "@/components/ui/TextField";
import { useSignupMutation } from "@/lib/api/generated";
import { signupSchema } from "@/lib/auth/schemas";
import { useEnsureCsrf } from "@/lib/auth/useEnsureCsrf";
import { COUNTRIES, guessCountry } from "@/lib/countries";
import { applyServerErrors, zodResolver } from "@/lib/forms";

type Values = z.infer<typeof signupSchema>;

const FIELDS = [
  "firm_name",
  "full_name",
  "email",
  "password",
  "country",
] as const;
const COUNTRY_OPTIONS = [{ value: "", label: "Choose…" }, ...COUNTRIES];

/** The browser's zone, if it is a real IANA name (some report "Etc/Unknown"). */
function browserTimezone(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return zone && Intl.supportedValuesOf("timeZone").includes(zone)
    ? zone
    : "UTC";
}

export function SignupForm() {
  const ensureCsrf = useEnsureCsrf();
  const [signup] = useSignupMutation();
  const [sentTo, setSentTo] = useState<string>();
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(signupSchema),
    defaultValues: { country: "" },
  });

  useEffect(() => {
    // Browser-only guess; the server render cannot know it.
    const country = guessCountry(navigator.languages);
    if (country) setValue("country", country);
  }, [setValue]);

  const onSubmit = handleSubmit(async (values) => {
    setFormError(undefined);
    try {
      await ensureCsrf();
      // The same 202 whether or not the address has an account (no enumeration).
      await signup({
        signupRequest: { ...values, timezone: browserTimezone() },
      }).unwrap();
      setSentTo(values.email);
    } catch (error) {
      setFormError(applyServerErrors(error, setError, FIELDS));
    }
  });

  if (sentTo) {
    return (
      <div className="flex flex-col gap-4">
        <PageHeading focus>Check your email</PageHeading>
        <p className="text-sm text-muted">
          We&apos;ve sent a link to{" "}
          <strong className="text-ink">{sentTo}</strong>. Open it to verify your
          address, then sign in. The link works for 24 hours.
        </p>
        <p className="text-sm text-muted">
          No email? Check your spam folder, or sign up again with the same
          address to get a new link.
        </p>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <PageHeading>Create your account</PageHeading>
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label="Practice name"
        autoComplete="organization"
        error={errors.firm_name?.message}
        {...register("firm_name")}
      />
      <TextField
        label="Your name"
        autoComplete="name"
        error={errors.full_name?.message}
        {...register("full_name")}
      />
      <TextField
        label="Email"
        type="email"
        autoComplete="email"
        error={errors.email?.message}
        {...register("email")}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="new-password"
        hint="At least 12 characters. A long phrase is easiest to remember."
        error={errors.password?.message}
        {...register("password")}
      />
      <SelectField
        label="Country"
        options={COUNTRY_OPTIONS}
        error={errors.country?.message}
        {...register("country")}
      />
      <p className="text-xs text-muted">
        We use your browser&apos;s time zone; you can change it later in
        settings.
      </p>
      <Button type="submit" loading={isSubmitting}>
        Create account
      </Button>
      <p className="text-sm text-muted">
        Already have an account?{" "}
        <Link
          href="/login"
          className="text-brand underline-offset-2 hover:underline"
        >
          Sign in
        </Link>
      </p>
    </form>
  );
}
