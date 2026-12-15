"use client";

import { useDropTokenFromUrl } from "./useDropTokenFromUrl";

/** For server pages that show no form: a malformed token (a truncated link) is cleared too. */
export function DropTokenFromUrl({ cleanPath }: { cleanPath: string }) {
  useDropTokenFromUrl(cleanPath);
  return null;
}
