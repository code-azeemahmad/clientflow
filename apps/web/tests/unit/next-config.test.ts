import { describe, expect, it } from "vitest";

import nextConfig from "../../next.config";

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
