/**
 * Client-side checks mirroring the API's limits (apps/api/app/modules/auth/schemas.py,
 * core/security.py). The server stays authoritative: its `errors[]` are shown as well.
 */
import { z } from "zod";

export const MIN_PASSWORD = 12;
export const MAX_PASSWORD = 128;
export const MAX_NAME = 120;
export const MAX_EMAIL = 254;
export const TOKEN_PATTERN = /^[A-Za-z0-9_-]{43}$/; // `new_token()`

export const email = z
  .string()
  .trim()
  .min(1, "Enter your email address.")
  .max(MAX_EMAIL, "That email address is too long.")
  .email("Enter a valid email address.");

/** A password being chosen: length only; the API checks common and email-like passwords. */
export const newPassword = z
  .string()
  .min(MIN_PASSWORD, `Use at least ${MIN_PASSWORD} characters.`)
  .max(MAX_PASSWORD, `Use at most ${MAX_PASSWORD} characters.`);

/** A password being typed to sign in: any length the API accepts as input. */
export const currentPassword = z
  .string()
  .min(1, "Enter your password.")
  .max(256, "That password is too long.");

export const personName = z
  .string()
  .trim()
  .min(1, "Enter your name.")
  .max(MAX_NAME, `Use at most ${MAX_NAME} characters.`);

export const firmName = z
  .string()
  .trim()
  .min(1, "Enter your practice's name.")
  .max(MAX_NAME, `Use at most ${MAX_NAME} characters.`);

export const code = z
  .string()
  .trim()
  .min(1, "Enter the code.")
  .max(64, "That code is too long.");

export const loginSchema = z.object({ email, password: currentPassword });

export const signupSchema = z.object({
  firm_name: firmName,
  full_name: personName,
  email,
  password: newPassword,
  country: z.string().regex(/^[A-Z]{2}$/, "Choose your country."),
});

export const passwordOnlySchema = z.object({ password: currentPassword });

export const forgotSchema = z.object({ email });

const MISMATCH = { message: "The passwords don't match.", path: ["confirm"] };

export const resetSchema = z
  .object({ new_password: newPassword, confirm: z.string() })
  .refine((value) => value.new_password === value.confirm, MISMATCH);

export const acceptInviteSchema = z
  .object({ full_name: personName, password: newPassword, confirm: z.string() })
  .refine((value) => value.password === value.confirm, MISMATCH);

export const codeSchema = z.object({ code });
