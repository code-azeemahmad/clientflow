/** Firm settings limits, mirroring apps/api/app/modules/firms/schemas.py. */
import { z } from "zod";

import { email, firmName } from "@/lib/auth/schemas";

export const MIN_THRESHOLD = 0.5;
export const MAX_THRESHOLD = 0.99;
export const MIN_RETENTION = 3;
export const MAX_RETENTION = 24;

/** At most two decimals, tolerating float noise (0.29 * 100 = 28.999…). */
const twoDecimals = (value: number) =>
  Math.abs(value * 100 - Math.round(value * 100)) < 1e-9;

export const firmSettingsSchema = z.object({
  name: firmName,
  timezone: z.string().min(1, "Choose a time zone."),
  ai_enabled: z.boolean(),
  ai_confidence_threshold: z
    .number({ error: "Enter a number." })
    .min(MIN_THRESHOLD, `Use ${MIN_THRESHOLD.toFixed(2)} or more.`)
    .max(MAX_THRESHOLD, `Use ${MAX_THRESHOLD} or less.`)
    .refine(twoDecimals, "Use at most 2 decimals."),
  retention_months: z
    .number({ error: "Enter a number." })
    .int("Use whole months.")
    .min(MIN_RETENTION, `Keep files at least ${MIN_RETENTION} months.`)
    .max(MAX_RETENTION, `Keep files at most ${MAX_RETENTION} months.`),
});

export type FirmSettingsValues = z.infer<typeof firmSettingsSchema>;

export const inviteSchema = z.object({
  email,
  role: z.enum(["staff", "owner"]),
});

export type InviteValues = z.infer<typeof inviteSchema>;
