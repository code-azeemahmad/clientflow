import type { NextConfig } from "next";

// Baseline headers. Nginx sets HSTS and the same headers in production (docs/security.md §5);
// setting them here too keeps `next dev` / `next start` representative.
// TODO(T8.6): nonce-based Content-Security-Policy per security.md §5 (set via proxy.ts).
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=()",
  },
];

// Email-link pages (and the client portal) carry a token in the URL: never send it on as a
// Referer, never cache the page (docs/design.md §8). Listed after the baseline so these values win. Next
// replaces Cache-Control on prerendered pages, so these pages are also `force-dynamic`.
// Nginx (T8) must not add a second Referrer-Policy on these paths: browsers use the last one.
const tokenPageHeaders = [
  { key: "Referrer-Policy", value: "no-referrer" },
  { key: "Cache-Control", value: "no-store" },
];
// The client portal: `/p/{token}` carries the link token; `/p/request` and `/p/preview` show a
// request to whoever holds the portal cookie.
export const TOKEN_PAGES = [
  "/verify-email",
  "/reset",
  "/invite/:token*",
  "/p/:path*",
];

// Staff pages show a firm's data: never cached, so Back after signing out cannot bring one
// back from the browser cache. The same list as the matcher in src/proxy.ts (a unit test keeps
// them equal); the (staff) layout is `force-dynamic` so Next keeps this Cache-Control.
const staffPageHeaders = [{ key: "Cache-Control", value: "no-store" }];
export const STAFF_PAGES = [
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
];

// Dev only: the browser calls `/api/v1/...` on the web origin (D-29) and Nginx forwards it in
// production. Locally `next dev` does it when API_INTERNAL_URL is set (compose.dev.yml), so the
// API's cookies stay host-only on the web origin. Never in a build: rewrites are baked into the
// output, and the API would then see every visitor as the web container's IP (one rate-limit
// and lockout bucket for everyone).
function devApiRewrites() {
  const apiInternalUrl = process.env.API_INTERNAL_URL;
  if (process.env.NODE_ENV !== "development" || !apiInternalUrl) return [];
  return [
    { source: "/api/:path*", destination: `${apiInternalUrl}/api/:path*` },
  ];
}

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  headers() {
    return Promise.resolve([
      { source: "/:path*", headers: securityHeaders },
      ...TOKEN_PAGES.map((source) => ({ source, headers: tokenPageHeaders })),
      ...STAFF_PAGES.map((source) => ({ source, headers: staffPageHeaders })),
    ]);
  },
  rewrites() {
    return Promise.resolve(devApiRewrites());
  },
};

export default nextConfig;
