/**
 * Form plumbing shared by every page: zod validation for react-hook-form (a few lines instead
 * of another dependency) and mapping the API's `errors[]` back onto the fields
 * (docs/coding-standards.md §3: always display server errors).
 */
import type {
  FieldErrors,
  FieldValues,
  Path,
  Resolver,
  UseFormSetError,
} from "react-hook-form";
import type { z } from "zod";

import type { Problem } from "@/lib/api/generated";

/**
 * zod validation for react-hook-form. Each issue goes on its field, nested paths included
 * (`items.2.title` lands on `errors.items[2].title`); the first issue per field wins.
 */
export function zodResolver<T extends FieldValues>(
  schema: z.ZodType<T>,
): Resolver<T> {
  return (values) => {
    const result = schema.safeParse(values);
    if (result.success) return { values: result.data, errors: {} };
    const errors: Record<string, unknown> = {};
    for (const issue of result.error.issues) {
      const path = issue.path.length ? issue.path.map(String) : ["root"];
      setOnce(errors, path, { type: issue.code, message: issue.message });
    }
    return { values: {}, errors: errors as FieldErrors<T> };
  };
}

function setOnce(
  target: Record<string, unknown>,
  path: string[],
  value: unknown,
): void {
  let node = target;
  for (const [index, key] of path.entries()) {
    if (index === path.length - 1) {
      node[key] ??= value;
      return;
    }
    const next = node[key];
    if (typeof next !== "object" || next === null || "message" in next) {
      if (next !== undefined) return; // an error is already on the parent field
      node[key] = /^\d+$/.test(path[index + 1] ?? "") ? [] : {};
    }
    node = node[key] as Record<string, unknown>;
  }
}

/** The RFC 9457 body of a failed API call, if the API answered with one. */
export function problemOf(error: unknown): Problem | undefined {
  if (typeof error !== "object" || error === null || !("data" in error))
    return undefined;
  const data: unknown = error.data;
  if (typeof data !== "object" || data === null) return undefined;
  if (!("status" in data) || !("code" in data) || !("detail" in data))
    return undefined;
  return data as Problem;
}

export function statusOf(error: unknown): number | undefined {
  if (typeof error !== "object" || error === null || !("status" in error))
    return undefined;
  return typeof error.status === "number" ? error.status : undefined;
}

export const GENERIC_ERROR = "Something went wrong. Please try again.";

/** A sentence for errors that belong to no field. */
export function errorMessage(error: unknown): string {
  const status = statusOf(error);
  if (status === undefined)
    return "We couldn't reach ClientFlow. Check your connection and try again.";
  if (status === 429)
    return "Too many attempts. Wait a few minutes, then try again.";
  if (status >= 500)
    return "ClientFlow is having trouble right now. Please try again shortly.";
  return problemOf(error)?.detail ?? GENERIC_ERROR;
}

/**
 * Put each server field error on its field. Returns a message for the form as a whole when
 * some error matched no field (or there were none), else undefined.
 */
export function applyServerErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
): string | undefined {
  const fieldErrors = problemOf(error)?.errors ?? [];
  let unmatched = fieldErrors.length === 0;
  const seen = new Set<string>();
  for (const item of fieldErrors) {
    const field = fields.find((name) => name === item.field);
    if (field === undefined) {
      unmatched = true;
    } else if (!seen.has(field)) {
      seen.add(field); // first message per field: the API lists the most important first
      setError(
        field,
        { type: item.code, message: item.message },
        { shouldFocus: seen.size === 1 },
      );
    }
  }
  return unmatched ? errorMessage(error) : undefined;
}

export function fieldErrorCode(
  error: unknown,
  field: string,
): string | undefined {
  return problemOf(error)?.errors?.find((item) => item.field === field)?.code;
}
