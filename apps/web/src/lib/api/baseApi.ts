/**
 * The empty RTK Query API that `generated.ts` (make openapi) injects its endpoints into.
 * Same-origin calls with the session cookie; every request carries the double-submit CSRF
 * header read from the `cf_csrf` cookie (docs/security.md §5).
 *
 * The contract's paths already start with `/api/v1` (FastAPI mounts the routers there), so the
 * base URL adds nothing: a `/api/v1` base would produce `/api/v1/api/v1/...` (D-29).
 * Being relative, it works in the browser only: queries must not run during a server render.
 */
import { createApi, fetchBaseQuery } from "@reduxjs/toolkit/query/react";

export const API_BASE_URL = "";
export const CSRF_COOKIE = "cf_csrf";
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

// Sent on every request, GETs included (harmless; the server checks it on non-GET only),
// so mutations generated later can never forget it.
export function withCsrfHeader(headers: Headers): Headers {
  if (typeof document === "undefined") return headers; // server render: no browser cookies
  const token = readCookie(CSRF_COOKIE, document.cookie);
  if (token) headers.set(CSRF_HEADER, token);
  return headers;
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
    }),
  ),
  endpoints: () => ({}),
});
