import { afterEach, describe, expect, it, vi } from "vitest";

import {
  CSRF_HEADER,
  SERVER_RENDER_ERROR,
  browserOnly,
  csrfCookieName,
  readCookie,
  serializeParams,
  withCsrfHeader,
} from "@/lib/api/baseApi";
import { api } from "@/lib/api/generated";
import { makeStore } from "@/store";

function clearCookies(): void {
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0]?.trim();
    if (name)
      document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
}

afterEach(() => {
  clearCookies();
  vi.unstubAllGlobals();
});

describe("csrfCookieName", () => {
  it("uses the __Host- name on https and the plain one on http, as the API does", () => {
    expect(csrfCookieName("https:")).toBe("__Host-cf_csrf");
    expect(csrfCookieName("http:")).toBe("cf_csrf");
  });

  it("never falls back to the other name", () => {
    // On https a plain cf_csrf could have been planted by a neighbouring subdomain.
    const name = csrfCookieName("https:");
    expect(readCookie(name, "cf_csrf=planted")).toBeUndefined();
  });
});

describe("readCookie", () => {
  it("finds a cookie among others and decodes it", () => {
    expect(readCookie("cf_csrf", "a=1; cf_csrf=abc%2B1; b=2")).toBe("abc+1");
  });

  it("matches the whole name, not a prefix or suffix", () => {
    expect(readCookie("cf_csrf", "xcf_csrf=1; cf_csrf_old=2")).toBeUndefined();
  });

  it("keeps '=' inside the value", () => {
    expect(readCookie("cf_csrf", "cf_csrf=a=b")).toBe("a=b");
  });

  it("ignores malformed encodings and empty strings", () => {
    expect(readCookie("cf_csrf", "cf_csrf=%E0%A4%A")).toBeUndefined();
    expect(readCookie("cf_csrf", "")).toBeUndefined();
  });
});

describe("withCsrfHeader", () => {
  it("sets the header from the cf_csrf cookie", () => {
    document.cookie = "cf_csrf=token-123; path=/";

    expect(withCsrfHeader(new Headers()).get(CSRF_HEADER)).toBe("token-123");
  });

  it("sends no header without the cookie", () => {
    expect(withCsrfHeader(new Headers()).has(CSRF_HEADER)).toBe(false);
  });
});

describe("generated client", () => {
  it("calls the contract path once, same-origin, with the CSRF header", async () => {
    document.cookie = "cf_csrf=token-456; path=/";
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(
      async () =>
        new Response(JSON.stringify({ status: "ok" }), {
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    // Node's Request rejects relative URLs; browsers resolve them against the page.
    vi.stubGlobal(
      "Request",
      class extends Request {
        constructor(input: RequestInfo | URL, init?: RequestInit) {
          super(
            typeof input === "string"
              ? new URL(input, window.location.href)
              : input,
            init,
          );
        }
      },
    );
    const store = makeStore();

    const result = await store.dispatch(api.endpoints.healthz.initiate());

    expect(result.error).toBeUndefined();
    expect(result.data).toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [call] = fetchMock.mock.calls;
    if (!call) throw new Error("fetch was not called");
    const [request] = call;
    expect(new URL(request.url).pathname).toBe("/api/v1/healthz");
    expect(request.credentials).toBe("same-origin");
    expect(request.headers.get(CSRF_HEADER)).toBe("token-456");
  });
});

describe("query strings", () => {
  it("leaves out null and undefined parameters instead of sending the text 'null'", async () => {
    const fetchMock = vi.fn<(request: Request) => Promise<Response>>(
      async () =>
        new Response(JSON.stringify({ items: [], next_cursor: null }), {
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal(
      "Request",
      class extends Request {
        constructor(input: RequestInfo | URL, init?: RequestInit) {
          super(
            typeof input === "string"
              ? new URL(input, window.location.href)
              : input,
            init,
          );
        }
      },
    );

    await makeStore().dispatch(
      api.endpoints.listClients.initiate({
        q: null,
        cursor: null,
        archived: undefined,
        limit: 10,
      }),
    );

    const request = fetchMock.mock.calls[0]?.[0];
    expect(request && new URL(request.url).search).toBe("?limit=10");
  });

  it("serializes values as text and repeats the key for lists", () => {
    expect(
      serializeParams({
        q: "a b",
        archived: false,
        status: ["sent", "draft"],
        x: null,
      }),
    ).toBe("q=a+b&archived=false&status=sent&status=draft");
  });
});

describe("browserOnly", () => {
  it("refuses to query outside the browser without calling fetch", async () => {
    const inner = vi.fn();
    const query = browserOnly(inner, () => false);

    const result = await query("/api/v1/healthz", {} as never, {});

    expect(result).toEqual({
      error: { status: "CUSTOM_ERROR", error: SERVER_RENDER_ERROR },
    });
    expect(inner).not.toHaveBeenCalled();
  });
});
