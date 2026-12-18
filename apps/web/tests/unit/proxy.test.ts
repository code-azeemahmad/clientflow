// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { config, proxy } from "@/proxy";

describe("proxy", () => {
  it("sends a visitor without a session cookie to sign in, keeping where they were going", () => {
    const response = proxy(
      new NextRequest("http://localhost:3000/settings?tab=members"),
    );

    expect(response.status).toBe(307);
    const location = new URL(response.headers.get("location") ?? "");
    expect(location.pathname).toBe("/login");
    expect(location.searchParams.get("next")).toBe("/settings?tab=members");
  });

  it.each(["cf_session", "__Host-cf_session"])(
    "lets a request with a %s cookie through for the API to judge",
    (name) => {
      const request = new NextRequest("http://localhost:3000/dashboard", {
        headers: { cookie: `${name}=anything` },
      });

      expect(proxy(request).headers.get("x-middleware-next")).toBe("1");
    },
  );

  it("guards the staff pages only", () => {
    expect(config.matcher).toContain("/settings/:path*");
    expect(
      config.matcher.some((path) =>
        /^\/(login|signup|mfa|reset|invite|api)/.test(path),
      ),
    ).toBe(false);
  });
});
