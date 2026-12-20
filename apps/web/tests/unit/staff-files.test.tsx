import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NotificationBell } from "@/components/notifications/NotificationBell";
import { NotificationList } from "@/components/notifications/NotificationList";
import { RequestDetailView } from "@/components/requests/RequestDetailView";
import type {
  NotificationOut,
  RequestDetail,
  UploadOut,
} from "@/lib/api/generated";

import { problem, renderWithStore, router, stubApi } from "./support";

vi.mock(
  "next/navigation",
  async () => (await import("./support")).nextNavigationMock,
);

const REQUEST_ID = "55555555-5555-4555-8555-555555555555";
const UPLOAD_ID = "77777777-7777-4777-8777-777777777777";
const REQUEST_ROUTE = `GET /api/v1/requests/${REQUEST_ID}`;
const ok = (body: unknown) => ({ status: 200, body });
const BASE = {
  "GET /api/v1/firm/members": ok({ items: [] }),
  "GET /api/v1/doc-types": ok({ items: [] }),
};

function item(
  id: string,
  title: string,
  status: RequestDetail["items"][number]["status"],
): RequestDetail["items"][number] {
  return {
    id,
    title,
    status,
    help_text: null,
    expected_doc_type: "other",
    required: true,
    allow_multiple: false,
    position: 0,
    status_note: null,
    reviewed_by: null,
    reviewed_at: null,
  };
}

function upload(overrides: Partial<UploadOut> = {}): UploadOut {
  return {
    id: UPLOAD_ID,
    item_id: "bank",
    filename: "march.pdf",
    status: "clean",
    content_type: "application/pdf",
    size_bytes: 2048,
    page_count: 2,
    uploaded_by_kind: "client",
    created_at: "2026-12-18T10:00:00Z",
    scanned_at: "2026-12-18T10:01:00Z",
    ai_check: null,
    ...overrides,
  };
}

function detail(
  uploads: UploadOut[],
  overrides: {
    status?: RequestDetail["request"]["status"];
    items?: RequestDetail["items"];
  } = {},
): RequestDetail {
  return {
    request: {
      id: REQUEST_ID,
      client: { id: "client", display_name: "Acme Ltd" },
      title: "Q1 bookkeeping",
      status: overrides.status ?? "in_progress",
      overdue: false,
      due_date: "2027-01-14",
      period_start: null,
      period_end: null,
      progress: { done: 0, total: 2 },
      assigned_user_id: null,
      created_by: "user",
      reminders: { enabled: true, interval_days: 3 },
      reminder_count: 0,
      next_reminder_at: null,
      recurrence: null,
      sent_at: null,
      completed_at: null,
      cancelled_at: null,
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
    },
    items: overrides.items ?? [
      item("bank", "Bank statements", "received"),
      item("payroll", "Payroll", "missing"),
    ],
    uploads,
    emails: [],
  };
}

const show = () =>
  renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

beforeEach(() => router.push.mockReset());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("files on a request", () => {
  it("says why a file was sent again", async () => {
    stubApi({
      [`GET /api/v1/requests/${REQUEST_ID}`]: ok(
        detail([], {
          items: [
            {
              ...item("bank", "Bank statements", "received"),
              status_note: "Send March too.",
            },
          ],
        }),
      ),
    });
    show();

    expect(
      await screen.findByText("Sent again after you asked:"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Send March too\./)).toBeInTheDocument();
  });

  const PREVIEW = `GET /api/v1/uploads/${UPLOAD_ID}/preview-url`;
  const URL_ = {
    url: "https://storage.example/inline",
    expires_at: "2026-12-18T10:02:00Z",
  };

  function fakeTab() {
    const tab = {
      opener: window as unknown,
      close: vi.fn(),
      location: { replace: vi.fn() },
    };
    vi.stubGlobal(
      "open",
      vi.fn(() => tab),
    );
    return tab;
  }

  it("opens a PDF in a tab cut off from this one, never in a frame", async () => {
    const tab = fakeTab();
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([upload()])),
      [PREVIEW]: ok(URL_),
    });
    show();
    expect(await screen.findByText(/2 KB · 2 pages/)).toBeInTheDocument();
    expect(calls.some((call) => call.route === PREVIEW)).toBe(false); // audited: on demand

    await userEvent.click(
      screen.getByRole("button", { name: /^Preview march.pdf/ }),
    );
    await waitFor(() =>
      expect(tab.location.replace).toHaveBeenCalledWith(URL_.url),
    );
    expect(tab.opener).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();
    expect(calls.filter((call) => call.route === PREVIEW)).toHaveLength(1);
  });

  it("closes the empty tab when the preview is refused", async () => {
    const tab = fakeTab();
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([upload()])),
      [PREVIEW]: problem(409, "upload_not_clean", "Not scanned yet."),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: /^Preview march.pdf/ }),
    );
    expect(await screen.findByText("Not scanned yet.")).toBeInTheDocument();
    expect(tab.close).toHaveBeenCalled();
    expect(tab.location.replace).not.toHaveBeenCalled();
  });

  it("says so when the browser blocks the tab", async () => {
    vi.stubGlobal(
      "open",
      vi.fn(() => null),
    );
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([upload()])),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: /^Preview march.pdf/ }),
    );
    expect(await screen.findByText(/blocked the new tab/)).toBeInTheDocument();
    expect(calls.some((call) => call.route === PREVIEW)).toBe(false);
  });

  it("accepts an item from the photo dialog", async () => {
    const photo = upload({ filename: "p60.png", content_type: "image/png" });
    const patch = `PATCH /api/v1/requests/${REQUEST_ID}/items/bank`;
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([photo])),
      [PREVIEW]: ok(URL_),
      [patch]: ok(detail([photo])),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Preview p60.png" }),
    );
    const image = await screen.findByAltText("Preview of p60.png");
    expect(image).toHaveAttribute("referrerpolicy", "no-referrer");
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Accept",
      }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await waitFor(() =>
      expect(calls.find((call) => call.route === patch)?.body).toEqual({
        status: "accepted",
      }),
    );
    expect(calls.filter((call) => call.route === PREVIEW)).toHaveLength(1);
  });

  it("shows an image, and says so when it can't", async () => {
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(
        detail([upload({ filename: "p60.png", content_type: "image/png" })]),
      ),
      [`GET /api/v1/uploads/${UPLOAD_ID}/preview-url`]: ok({
        url: "https://storage.example/inline",
        expires_at: "2026-12-18T10:02:00Z",
      }),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Preview p60.png" }),
    );
    const image = await screen.findByAltText("Preview of p60.png");
    act(() => {
      image.dispatchEvent(new Event("error"));
    });
    expect(await screen.findByText(/can't be shown here/)).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Load it again" }),
    );
    expect(
      await screen.findByAltText("Preview of p60.png"),
    ).toBeInTheDocument();
    expect(
      calls.filter((call) => call.route.includes("preview-url")),
    ).toHaveLength(2);
  });

  it.each<[UploadOut["status"], string]>([
    ["pending_upload", "Not finished"],
    ["scanning", "Checking…"],
    ["infected", "Blocked: malware"],
    ["rejected_type", "Not a valid file"],
  ])("never opens a %s file", async (status, label) => {
    stubApi({ ...BASE, [REQUEST_ROUTE]: ok(detail([upload({ status })])) });
    show();
    expect(await screen.findByText(label)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /^(Preview|Download|Move \w+\.)/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Delete march.pdf" }),
    ).toBeInTheDocument();
  });

  it("keeps the file of an accepted item where it is", async () => {
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(
        detail([upload()], {
          items: [
            item("bank", "Bank statements", "accepted"),
            item("payroll", "Payroll", "missing"),
          ],
        }),
      ),
    });
    show();
    await screen.findByRole("button", { name: /^Preview march.pdf/ });
    expect(
      screen.queryByRole("button", { name: /(Delete|Move) march.pdf/ }),
    ).not.toBeInTheDocument();
  });

  it("files an upload whose item was removed under another item", async () => {
    const route = `PATCH /api/v1/uploads/${UPLOAD_ID}`;
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([upload({ item_id: null })])),
      [route]: ok(detail([upload({ item_id: "payroll" })])),
    });
    show();
    expect(
      await screen.findByRole("heading", { name: "Files without an item" }),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Move march.pdf" }),
    );
    await userEvent.selectOptions(
      screen.getByLabelText("Move march.pdf to"),
      "Payroll",
    );
    await userEvent.click(screen.getByRole("button", { name: "Move file" }));
    await waitFor(() =>
      expect(calls.find((call) => call.route === route)?.body).toEqual({
        item_id: "payroll",
      }),
    );
  });

  it("deletes only after confirming, and shows why it was refused", async () => {
    const route = `DELETE /api/v1/uploads/${UPLOAD_ID}`;
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([upload()])),
      [route]: problem(409, "upload_moved", "The file was moved meanwhile."),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Delete march.pdf" }),
    );
    expect(calls.some((call) => call.route === route)).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(
      await screen.findByText("The file was moved meanwhile."),
    ).toBeInTheDocument();
  });

  it("refreshes by itself while a file is being checked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: [
        ok(detail([upload({ status: "scanning" })])),
        ok(detail([upload()])),
      ],
    });
    show();
    expect(await screen.findByText("Checking…")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(await screen.findByText("Safe to open")).toBeInTheDocument();
  });
});

describe("the client's link", () => {
  const EXPIRES = "2027-01-28T23:59:59Z";

  it("sends a draft and says the link was emailed", async () => {
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: [
        ok(detail([], { status: "draft" })),
        ok(detail([], { status: "sent" })),
      ],
      [`POST /api/v1/requests/${REQUEST_ID}/send`]: ok({
        sent_at: "2026-12-18T10:00:00Z",
        email_status: "queued",
        expires_at: EXPIRES,
      }),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Send to client" }),
    );
    expect(
      await screen.findByText(/We are emailing .+ a private link/),
    ).toBeInTheDocument();
    // Still there once the refetched request is no longer a draft.
    expect(
      await screen.findByRole("button", { name: "Email a new link" }),
    ).toBeInTheDocument();
  });

  it("emails a new link only after confirming", async () => {
    const route = `POST /api/v1/requests/${REQUEST_ID}/portal-link`;
    const calls = stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([])),
      [route]: ok({ email_status: "suppressed", expires_at: EXPIRES }),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Email a new link" }),
    );
    expect(calls.some((call) => call.route === route)).toBe(false);
    await userEvent.click(
      screen.getByRole("button", { name: "Email new link" }),
    );
    expect(
      await screen.findByText(/Demo practices send no email/),
    ).toBeInTheDocument();
  });

  it("opens the preview as the client", async () => {
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([])),
      [`POST /api/v1/requests/${REQUEST_ID}/preview-portal`]: ok({
        redirect: "/p/preview",
      }),
    });
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Open as client" }),
    );
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(
        `/p/preview?request=${REQUEST_ID}`,
      ),
    );
  });

  it("is not offered once the request is cancelled", async () => {
    stubApi({
      ...BASE,
      [REQUEST_ROUTE]: ok(detail([], { status: "cancelled" })),
    });
    show();
    await screen.findByRole("heading", { name: "Q1 bookkeeping" });
    expect(screen.queryByText("Client access")).not.toBeInTheDocument();
  });
});

describe("notifications", () => {
  const page = (items: NotificationOut[], unread: number) => ({
    ...ok({ items, next_cursor: null }),
    headers: { "X-Unread-Count": String(unread) },
  });
  const NEWS: NotificationOut = {
    id: "n1",
    kind: "upload_received",
    title: "Acme <b>Ltd</b> sent a file",
    link_path: `/requests/${REQUEST_ID}`,
    payload: {},
    read_at: null,
    created_at: "2026-12-18T10:00:00Z",
  };

  it("the bell shows the unread count and polls every 30 s", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stubApi({
      "GET /api/v1/notifications": [page([NEWS], 1), page([NEWS], 120)],
    });
    renderWithStore(<NotificationBell />);
    expect(
      await screen.findByRole("link", { name: "Notifications, 1 unread" }),
    ).toHaveAttribute("href", "/notifications");
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(
      await screen.findByRole("link", { name: "Notifications, 120 unread" }),
    ).toBeInTheDocument();
    expect(screen.getByText("99+")).toBeInTheDocument();
  });

  it("lists titles as text and marks one read when it is opened", async () => {
    const calls = stubApi({
      "GET /api/v1/notifications": page([NEWS], 1),
      "POST /api/v1/notifications/read": { status: 204 },
    });
    renderWithStore(<NotificationList />);
    const link = await screen.findByRole("link", {
      name: /^Unread:\s*Acme <b>Ltd<\/b> sent a file$/,
    });
    expect(link).toHaveAttribute("href", `/requests/${REQUEST_ID}`);
    await userEvent.click(link);
    await waitFor(() =>
      expect(calls.find((call) => call.route.startsWith("POST"))?.body).toEqual(
        { ids: ["n1"] },
      ),
    );
  });

  it("never links away from the app", async () => {
    stubApi({
      "GET /api/v1/notifications": page(
        [{ ...NEWS, link_path: "//evil.example" }],
        1,
      ),
    });
    renderWithStore(<NotificationList />);
    expect(await screen.findByRole("link")).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });

  it("marks all as read", async () => {
    const calls = stubApi({
      "GET /api/v1/notifications": page([NEWS], 1),
      "POST /api/v1/notifications/read": { status: 204 },
    });
    renderWithStore(<NotificationList />);
    const button = screen.getByRole("button", { name: "Mark all as read" });
    await waitFor(() => expect(button).toBeEnabled());
    await userEvent.click(button);
    await waitFor(() =>
      expect(calls.find((call) => call.route.startsWith("POST"))?.body).toEqual(
        { all: true },
      ),
    );
  });
});
