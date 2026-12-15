"use client";

import { useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { codeSchema } from "@/lib/auth/schemas";
import { applyServerErrors, zodResolver } from "@/lib/forms";

type Values = z.infer<typeof codeSchema>;

type CodeFormProps = {
  label: string;
  hint: string;
  submitLabel: string;
  recovery?: boolean;
  /** Resolves when accepted; throws the API error otherwise. */
  onCode: (code: string) => Promise<void>;
  /** Handles errors that need more than a message (409, 401); true when handled. */
  onError?: (error: unknown) => boolean;
  children?: ReactNode;
};

export function CodeForm({
  label,
  hint,
  submitLabel,
  recovery,
  onCode,
  onError,
  children,
}: CodeFormProps) {
  const [formError, setFormError] = useState<string>();
  const {
    register,
    handleSubmit,
    setError,
    resetField,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(codeSchema) });

  const onSubmit = handleSubmit(async ({ code }) => {
    setFormError(undefined);
    try {
      await onCode(code);
    } catch (error) {
      if (onError?.(error)) return;
      resetField("code", { keepError: true });
      setFormError(applyServerErrors(error, setError, ["code"]));
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      {children}
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      <TextField
        label={label}
        hint={hint}
        autoComplete={recovery ? "off" : "one-time-code"}
        inputMode={recovery ? "text" : "numeric"}
        spellCheck={false}
        className="font-mono tracking-wider"
        error={errors.code?.message}
        {...register("code")}
      />
      <Button type="submit" loading={isSubmitting}>
        {submitLabel}
      </Button>
    </form>
  );
}
