import { z } from "zod";

/** Mirrors the API caps (apps/api/app/modules/clients/schemas.py); the API has the last word. */
export const MAX_NAME = 200;
export const MAX_NOTES = 2000;

const optional = (max: number) =>
  z.string().trim().max(max, `Use at most ${max} characters.`);

export const clientSchema = z.object({
  display_name: z
    .string()
    .trim()
    .min(1, "Enter the client's name.")
    .max(MAX_NAME, `Use at most ${MAX_NAME} characters.`),
  email: z
    .string()
    .trim()
    .email("Enter an email address like name@example.com."),
  phone: optional(40),
  external_ref: optional(100),
  notes: optional(MAX_NOTES),
});

export type ClientValues = z.infer<typeof clientSchema>;

export const CLIENT_FIELDS = [
  "display_name",
  "email",
  "phone",
  "external_ref",
  "notes",
] as const;

/** Empty optional fields go to the API as null ("not set"), never as "". */
export function toClientBody(values: ClientValues) {
  return {
    display_name: values.display_name,
    email: values.email,
    phone: values.phone || null,
    external_ref: values.external_ref || null,
    notes: values.notes || null,
  };
}
