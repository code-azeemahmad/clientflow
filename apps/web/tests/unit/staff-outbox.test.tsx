import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Outbox } from "@/components/outbox/Outbox";
import type { EmailOut } from "@/lib/api/generated";

import {
  problem,
  renderWithStore,
  router,
  stubApi,
  type Routes,
} from "./support";

vi.mock(
  "next/navigation",
  async () => (await import("./support")).nextNavigationMock,
);

const REQUEST_ID = "55555555-5555-4555-8555-555555555555";
const EMAIL: EmailOut = {
  id: "77777777-7777-4777-8777-777777777777",
  request_id: REQUEST_ID,
  kind: "item_rejected",
  to_email: "jane@example.com",
  subject: "Please replace a document",
  status: "failed",
  reason: "daily_email_limit",
  created_at: "2026-12-18T23:30:00Z",
  sent_at: null,
};
const LIST = "GET /api/v1/outbox";
const PREVIEW = `GET /api/v1/outbox/${EMAIL.id}/preview`;

const me = (isDemo = false) => ({
  status: 200,
  body: { firm: { timezone: "Asia/Karachi" }, is_demo: isDemo },
});
const page = (items: EmailOut[], next_cursor: string | null = null) => ({
  status: 200,
  body: { items, next_cursor },
});

function renderOutbox(routes: Routes, isDemo = false) {
  const calls = stubApi({ "GET /api/v1/auth/me": me(isDemo), ...routes });
  renderWithStore(<Outbox />);
  return calls;
}

beforeEach(() => vi.clearAllMocks());
afterEach(() => vi.unstubAllGlobals());

describe("outbox", () => {
  it("lists emails and says why one was not sent", async () => {
    renderOutbox({ [LIST]: page([EMAIL]) });

    const row = (await screen.findByText(EMAIL.subject)).closest("li");
    expect(row).not.toBeNull();
    const inRow = within(row as HTMLElement);
    expect(inRow.getByText("Not sent")).toBeVisible();
    expect(inRow.getByText(/daily email limit was reached/)).toBeVisible();
    expect(await inRow.findByText("19 Dec 2026")).toBeVisible(); // the firm's day
    expect(inRow.getByRole("link", { name: "View request" })).toHaveAttribute(
      "href",
      `/requests/${REQUEST_ID}`,
    );
    expect(screen.queryByText(/Demo practices/)).not.toBeInTheDocument();
  });

  it("tells a demo practice that nothing is really sent", async () => {
    renderOutbox(
      { [LIST]: page([{ ...EMAIL, status: "suppressed", reason: null }]) },
      true,
    );

    expect(
      await screen.findByText(/Demo practices send no email/),
    ).toBeVisible();
  });

  it("filters by status and loads more", async () => {
    const user = userEvent.setup();
    const second = { ...EMAIL, id: "other", subject: "An older email" };
    renderOutbox({
      [LIST]: [page([EMAIL], "next"), page([second]), page([])],
    });

    await user.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("An older email")).toBeVisible();
    expect(screen.getByText(EMAIL.subject)).toBeVisible();

    await user.selectOptions(screen.getByLabelText("Status"), "failed");
    expect(
      await screen.findByText("No emails with this status."),
    ).toBeVisible();
    const urls = vi
      .mocked(fetch)
      .mock.calls.map(([request]) => (request as Request).url);
    expect(urls.at(-1)).toMatch(/\/outbox\?status=failed$/);
  });

  it("shows the email in a frame that can do nothing, and opens the portal", async () => {
    const user = userEvent.setup();
    renderOutbox({
      [LIST]: page([EMAIL]),
      [PREVIEW]: { status: 200, body: "<p>Hello Jane</p>" },
      [`POST /api/v1/requests/${REQUEST_ID}/preview-portal`]: {
        status: 200,
        body: { redirect: "/p/preview" },
      },
    });

    await user.click(
      await screen.findByRole("button", { name: EMAIL.subject }),
    );
    const frame = await screen.findByTitle("Email preview");
    expect(screen.getByText(/This email was not sent/)).toBeVisible();
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame).not.toHaveAttribute("src");
    expect(frame.getAttribute("srcdoc")).toContain("<p>Hello Jane</p>");

    await user.click(screen.getByRole("button", { name: "Open as client" }));
    await vi.waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(
        `/p/preview?request=${REQUEST_ID}`,
      ),
    );
  });

  it("says so when the preview cannot be loaded", async () => {
    const user = userEvent.setup();
    renderOutbox({
      [LIST]: page([EMAIL]),
      [PREVIEW]: problem(404, "not_found", "Not found."),
    });

    await user.click(
      await screen.findByRole("button", { name: EMAIL.subject }),
    );

    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByTitle("Email preview")).not.toBeInTheDocument();
  });
});
