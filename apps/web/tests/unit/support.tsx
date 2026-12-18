/**
 * Component test helpers: a fresh store per render and a fake API keyed by "METHOD /path".
 * Unmatched calls fail the test, so a page cannot quietly call something unexpected.
 */
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { Provider } from "react-redux";
import { vi } from "vitest";

import { makeStore } from "@/store";

export type FakeResponse = {
  status: number;
  body?: unknown;
  headers?: Record<string, string>;
};
export type Routes = Record<string, FakeResponse | FakeResponse[]>;

export function renderWithStore(ui: ReactElement) {
  const store = makeStore();
  return { store, ...render(<Provider store={store}>{ui}</Provider>) };
}

export function problem(
  status: number,
  code: string,
  detail = code,
  errors?: unknown[],
) {
  return {
    status,
    body: {
      type: "about:blank",
      title: code,
      status,
      code,
      detail,
      request_id: "r",
      errors,
    },
  };
}

/** Stub fetch with `routes`; returns the calls made, as "METHOD /path" plus the JSON body. */
export function stubApi(routes: Routes) {
  const calls: { route: string; body: unknown; csrf: string | null }[] = [];
  const queues = new Map(
    Object.entries(routes).map(([route, value]) => [
      route,
      Array.isArray(value) ? [...value] : [value],
    ]),
  );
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
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const route = `${request.method} ${new URL(request.url).pathname}`;
      const text = await request.text();
      calls.push({
        route,
        body: text ? JSON.parse(text) : undefined,
        csrf: request.headers.get("X-CSRF-Token"),
      });
      const queue = queues.get(route);
      const next = queue && (queue.length > 1 ? queue.shift() : queue[0]);
      if (!next) throw new Error(`Unexpected API call: ${route}`);
      if (route === "GET /api/v1/auth/csrf")
        document.cookie = "cf_csrf=test-token; path=/";
      return new Response(
        next.body === undefined ? null : JSON.stringify(next.body),
        {
          status: next.status,
          headers: { "Content-Type": "application/json", ...next.headers },
        },
      );
    }),
  );
  return calls;
}

export function clearCookies(): void {
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0]?.trim();
    if (name)
      document.cookie = `${name}=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/`;
  }
}

export const router = { replace: vi.fn(), push: vi.fn(), refresh: vi.fn() };

/** `vi.mock("next/navigation", async () => (await import("./support")).nextNavigationMock)` */
export const nextNavigationMock = {
  useRouter: () => router,
  // A snapshot of the URL; unlike Next's hook it does not re-render on history changes.
  useSearchParams: () => new URLSearchParams(window.location.search),
};
