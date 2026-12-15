/**
 * Where to go after signing in. `next` comes from the URL, so anyone can craft it: accept a
 * same-origin path only, never `//host` or `/\host` (browsers read both as another origin) or
 * a full URL, or this is an open redirect.
 */
export const DEFAULT_AFTER_SIGN_IN = "/dashboard";

const PROBE_ORIGIN = "https://clientflow.invalid";

export function safeNext(value: string | null | undefined): string {
  if (!value?.startsWith("/")) return DEFAULT_AFTER_SIGN_IN;
  try {
    // URL parsing also strips tabs and newlines, as browsers do ("/\t/evil" is "//evil").
    const url = new URL(value, PROBE_ORIGIN);
    if (url.origin !== PROBE_ORIGIN) return DEFAULT_AFTER_SIGN_IN;
    // Parsing collapses dot segments: "/..//evil" has our origin but the path "//evil",
    // which a browser reads as another host. Check the path we would actually return.
    if (/^\/[/\\]/.test(url.pathname)) return DEFAULT_AFTER_SIGN_IN;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return DEFAULT_AFTER_SIGN_IN;
  }
}

/** First value of a Next `searchParams` entry. */
export function firstParam(
  value: string | string[] | undefined,
): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}
