/**
 * Route guard (Next 16 `proxy.ts`, formerly middleware). An optimistic check only, as the
 * Next docs advise: no session cookie on a staff page -> sign-in page. Whether the session is
 * valid, has passed MFA and may see the page is decided by the API (`/auth/me` in the staff
 * layout, and every endpoint). Signed-in visitors are not sent away from /login: a stale
 * cookie would bounce between /login and the staff pages.
 */
import { NextResponse, type NextRequest } from "next/server";

// `__Host-cf_session` when the site is served over https, `cf_session` on local http (see
// apps/api/app/core/cookies.py). Either will do here: this check is only a hint.
const SESSION_COOKIES = ["__Host-cf_session", "cf_session"];

export function proxy(request: NextRequest) {
  if (SESSION_COOKIES.some((name) => request.cookies.has(name)))
    return NextResponse.next();
  const login = request.nextUrl.clone();
  login.pathname = "/login";
  login.search = "";
  login.searchParams.set(
    "next",
    `${request.nextUrl.pathname}${request.nextUrl.search}`,
  );
  return NextResponse.redirect(login);
}

// Staff pages (docs/design.md §6). Literal strings: Next reads the matcher at build time.
export const config = {
  matcher: [
    "/dashboard/:path*",
    "/clients/:path*",
    "/requests/:path*",
    "/review/:path*",
    "/templates/:path*",
    "/notifications/:path*",
    "/outbox/:path*",
    "/recurring/:path*",
    "/settings/:path*",
    "/billing/:path*",
    "/audit/:path*",
  ],
};
