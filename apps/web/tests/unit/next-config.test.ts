import { afterEach, describe, expect, it, vi } from "vitest";

import nextConfig, { STAFF_PAGES, TOKEN_PAGES } from "../../next.config";
import { config as proxyConfig } from "../../src/proxy";

describe("next.config security baseline", () => {
  it("builds standalone output and hides the X-Powered-By header", () => {
    expect(nextConfig.output).toBe("standalone");
    expect(nextConfig.poweredByHeader).toBe(false);
  });

  it("applies the baseline security headers to every route", async () => {
    const rules = (await nextConfig.headers?.()) ?? [];
    const allRoutes = rules.find((rule) => rule.source === "/:path*");
    const headers = Object.fromEntries(
      (allRoutes?.headers ?? []).map(({ key, value }) => [
        key.toLowerCase(),
        value,
      ]),
    );

    expect(headers).toMatchObject({
      "x-content-type-options": "nosniff",
      "x-frame-options": "DENY",
      "referrer-policy": "strict-origin-when-cross-origin",
      "permissions-policy": "camera=(), microphone=(), geolocation=()",
    });
  });
});

async function headersFor(source: string) {
  const rules = (await nextConfig.headers?.()) ?? [];
  // Later rules win for the same key, as in Next.
  const merged: Record<string, string> = {};
  for (const rule of rules.filter(
    (item) => item.source === "/:path*" || item.source === source,
  )) {
    for (const { key, value } of rule.headers)
      merged[key.toLowerCase()] = value;
  }
  return merged;
}

describe("email-link pages", () => {
  it.each(TOKEN_PAGES)(
    "%s sends no Referer and is never cached",
    async (source) => {
      expect(await headersFor(source)).toMatchObject({
        "referrer-policy": "no-referrer",
        "cache-control": "no-store",
        "x-frame-options": "DENY",
      });
    },
  );

  it("covers the three link pages and the client portal", () => {
    expect(TOKEN_PAGES).toEqual([
      "/verify-email",
      "/reset",
      "/invite/:token*",
      "/p/:path*",
    ]);
  });
});

describe("staff pages", () => {
  it.each(STAFF_PAGES)("%s is never cached", async (source) => {
    expect(await headersFor(source)).toMatchObject({
      "cache-control": "no-store",
      "x-frame-options": "DENY",
    });
  });

  it("are exactly the pages the sign-in guard protects", () => {
    expect(STAFF_PAGES).toEqual(proxyConfig.matcher);
  });
});

describe("dev /api forwarding", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("forwards /api to API_INTERNAL_URL under next dev", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("API_INTERNAL_URL", "http://api:8000");

    expect(await nextConfig.rewrites?.()).toEqual([
      { source: "/api/:path*", destination: "http://api:8000/api/:path*" },
    ]);
  });

  it.each([
    ["production", "http://api:8000"],
    ["development", ""],
  ])("never forwards in %s or without a URL (%j)", async (mode, url) => {
    vi.stubEnv("NODE_ENV", mode);
    vi.stubEnv("API_INTERNAL_URL", url);

    expect(await nextConfig.rewrites?.()).toEqual([]);
  });
});
