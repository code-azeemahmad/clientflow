/**
 * The empty RTK Query API that `generated.ts` (make openapi) injects its endpoints into.
 * Same-origin calls with the session cookie; every request carries the double-submit CSRF
 * header read from the CSRF cookie (docs/security.md §5).
 *
 * The contract's paths already start with `/api/v1` (FastAPI mounts the routers there), so the
 * base URL adds nothing: a `/api/v1` base would produce `/api/v1/api/v1/...` (D-29).
 * Being relative, it works in the browser only: queries must not run during a server render.
 */
import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";

export const API_BASE_URL = "";
export const CSRF_COOKIE_BASE = "cf_csrf";
export const CSRF_HEADER = "X-CSRF-Token";

/** The value of cookie `name` from a `document.cookie` string, or undefined. */
export function readCookie(
  name: string,
  cookieString: string,
): string | undefined {
  for (const part of cookieString.split(";")) {
    const separator = part.indexOf("=");
    if (separator === -1) continue;
    if (part.slice(0, separator).trim() !== name) continue;
    const value = part.slice(separator + 1).trim();
    try {
      return decodeURIComponent(value);
    } catch {
      return undefined; // malformed encoding: send no header rather than a garbled one
    }
  }
  return undefined;
}

/**
 * The CSRF cookie's name, as the API sets it: `__Host-` prefixed on an https page, plain on
 * http (local `next dev`). Only that name is read, so a cookie planted under the other name by
 * a neighbouring subdomain is ignored.
 */
export function csrfCookieName(protocol: string): string {
  return protocol === "https:"
    ? `__Host-${CSRF_COOKIE_BASE}`
    : CSRF_COOKIE_BASE;
}

/** The CSRF token this browser holds, or undefined. */
export function csrfToken(): string | undefined {
  if (typeof document === "undefined") return undefined; // server render: no browser cookies
  return readCookie(csrfCookieName(window.location.protocol), document.cookie);
}

// Sent on every request, GETs included (harmless; the server checks it on non-GET only),
// so mutations generated later can never forget it.
export function withCsrfHeader(headers: Headers): Headers {
  const token = csrfToken();
  if (token) headers.set(CSRF_HEADER, token);
  return headers;
}

/**
 * Query string for the generated endpoints. The contract types optional filters as
 * `T | null`, and the default serializer would send `null` as the text "null" (a search for
 * "null", or `cursor=null` → 422 `invalid_cursor`). Null and undefined are left out; a list
 * repeats its key (`status=a&status=b`), as FastAPI reads list query parameters.
 */
export function serializeParams(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item === null || item === undefined) continue;
      search.append(key, String(item));
    }
  }
  return search.toString();
}

export const SERVER_RENDER_ERROR =
  "API queries run in the browser only (D-29); load server data another way.";

type BaseQuery = ReturnType<typeof fetchBaseQuery>;

/**
 * Refuse to run outside the browser. During a server render the request would carry neither
 * the user's cookies nor the CSRF header, so fail loudly instead of "fixing" it with an
 * absolute URL.
 */
export function browserOnly(
  baseQuery: BaseQuery,
  isBrowser: () => boolean = () => typeof window !== "undefined",
): BaseQuery {
  return (args, api, extraOptions) => {
    if (!isBrowser()) {
      return { error: { status: "CUSTOM_ERROR", error: SERVER_RENDER_ERROR } };
    }
    return baseQuery(args, api, extraOptions);
  };
}

export const baseApi = createApi({
  reducerPath: "api",
  baseQuery: browserOnly(
    fetchBaseQuery({
      baseUrl: API_BASE_URL,
      credentials: "same-origin", // never send cookies to another origin
      prepareHeaders: withCsrfHeader,
      paramsSerializer: serializeParams,
    }),
  ),
  endpoints: () => ({}),
});
