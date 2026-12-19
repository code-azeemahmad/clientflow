/** Reminders, recurrence and the email timeline on the staff pages. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RecurringList } from "@/components/recurring/RecurringList";
import { RequestDetailView } from "@/components/requests/RequestDetailView";
import { SettingsTabs } from "@/components/settings/SettingsTabs";
import type { RequestDetail, RequestOut } from "@/lib/api/generated";

import { problem, renderWithStore, stubApi, type Routes } from "./support";

vi.mock(
  "next/navigation",
  async () => (await import("./support")).nextNavigationMock,
);

const REQUEST_ID = "55555555-5555-4555-8555-555555555555";
const REQUEST = `/api/v1/requests/${REQUEST_ID}`;
const REMINDERS = {
  enabled: true,
  interval_days: 3,
  overdue_interval_days: 2,
  send_on_due_date: true,
  max_reminders: 6,
};

const me = (role = "owner") => ({
  status: 200,
  body: { role, is_demo: false, firm: { timezone: "Europe/London" } },
});

function detail(changes: Partial<RequestOut> = {}): RequestDetail {
  return {
    request: {
      id: REQUEST_ID,
      client: { id: "c", display_name: "Acme Ltd" },
      title: "VAT: Jan-Mar 2027",
      status: "sent",
      overdue: false,
      due_date: "2027-04-14",
      period_start: "2027-01-01",
      period_end: "2027-03-31",
      progress: { done: 0, total: 1 },
      assigned_user_id: null,
      created_by: "u",
      reminders: REMINDERS,
      reminder_count: 1,
      next_reminder_at: "2027-04-12T08:00:00Z",
      recurrence: null,
      sent_at: "2026-12-10T10:00:00Z",
      completed_at: null,
      cancelled_at: null,
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
      ...changes,
    },
    items: [],
    uploads: [],
    emails: [
      {
        id: "e1",
        request_id: REQUEST_ID,
        kind: "reminder",
        to_email: "acme@example.com",
        subject: "Reminder: 1 document still needed: VAT",
        status: "failed",
        reason: "daily_email_limit",
        created_at: "2026-12-13T09:00:00Z",
        sent_at: null,
      },
    ],
  };
}

function renderRequest(routes: Routes, changes: Partial<RequestOut> = {}) {
  const calls = stubApi({
    "GET /api/v1/auth/me": me(),
    "GET /api/v1/firm/members": { status: 200, body: { items: [] } },
    "GET /api/v1/doc-types": { status: 200, body: { items: [] } },
    [`GET ${REQUEST}`]: { status: 200, body: detail(changes) },
    ...routes,
  });
  renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);
  return calls;
}

beforeEach(() => window.history.replaceState(null, "", "/"));
afterEach(() => vi.unstubAllGlobals());

describe("request page", () => {
  it("shows the reminder policy and what was emailed", async () => {
    renderRequest({});

    expect(
      await screen.findByText(/Every 3 days, at most 6/),
    ).toHaveTextContent("1 sent, next on 12 Apr 2027");
    const emails = within(
      screen.getByRole("region", { name: "Emails to the client" }),
    );
    expect(emails.getByText(/1 document still needed/)).toBeVisible();
    expect(emails.getByText(/daily email limit was reached/)).toBeVisible();
    expect(emails.queryByText("View request")).not.toBeInTheDocument();
  });

  it("adds a new link's email to the list, and refreshes until it is sent", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const before = detail();
      const queued = {
        request_id: REQUEST_ID,
        to_email: "acme@example.com",
        created_at: "2026-12-14T09:00:00Z",
        sent_at: null,
        id: "e2",
        kind: "request_initial",
        subject: "Documents needed",
        status: "queued",
        reason: null,
      } as const;
      const ok = (body: RequestDetail) => ({ status: 200, body });
      const calls = renderRequest({
        [`GET ${REQUEST}`]: [
          ok(before),
          ok({ ...before, emails: [queued] }),
          ok({ ...before, emails: [{ ...queued, status: "sent" }] }),
        ],
        [`POST ${REQUEST}/portal-link`]: {
          status: 200,
          body: { email_status: "queued", expires_at: "2027-04-28T23:00:00Z" },
        },
      });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

      await user.click(
        await screen.findByRole("button", { name: "Email a new link" }),
      );
      await user.click(screen.getByRole("button", { name: "Email new link" }));
      expect(await screen.findByText("Waiting to send")).toBeVisible();

      await vi.advanceTimersByTimeAsync(31_000);
      const emails = screen.getByRole("region", {
        name: "Emails to the client",
      });
      expect(await within(emails).findByText("Sent")).toBeVisible();

      const reads = () =>
        calls.filter((call) => call.route === `GET ${REQUEST}`).length;
      expect(reads()).toBe(3);
      await vi.advanceTimersByTimeAsync(61_000);
      expect(reads()).toBe(3); // nothing left to wait for
    } finally {
      vi.useRealTimers();
    }
  });

  it("sends a reminder, then says when it is too soon for another", async () => {
    renderRequest({
      [`POST ${REQUEST}/remind`]: [
        {
          status: 202,
          body: { email_status: "queued", next_reminder_at: null },
        },
        problem(429, "rate_limited"),
      ],
    });
    const user = userEvent.setup();
    const button = await screen.findByRole("button", {
      name: "Send reminder now",
    });

    await user.click(button);
    expect(
      await screen.findByText("We are emailing Acme Ltd a reminder."),
    ).toBeVisible();

    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "You can send one reminder an hour",
    );
  });

  it.each(["draft", "complete"] as const)(
    "offers no reminder for a %s request",
    async (status) => {
      renderRequest({}, { status });
      await screen.findByRole("heading", { name: "Client access" });
      expect(
        screen.queryByRole("button", { name: "Send reminder now" }),
      ).not.toBeInTheDocument();
    },
  );

  it("changes only the reminder settings", async () => {
    const calls = renderRequest({
      [`PATCH ${REQUEST}`]: { status: 200, body: detail() },
    });
    const user = userEvent.setup();

    await user.click(
      await screen.findByRole("button", { name: "Edit request" }),
    );
    const most = screen.getByLabelText("At most (reminders)");
    await user.clear(most);
    await user.type(most, "21");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("At most 20.")).toBeVisible();
    await user.clear(most);
    await user.type(most, "2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(
        calls.find((call) => call.route === `PATCH ${REQUEST}`)?.body,
      ).toEqual({ reminders: { ...REMINDERS, max_reminders: 2 } }),
    );
  });

  it("stops a running series, from a complete request too", async () => {
    const recurrence = {
      every: "quarterly",
      lead_days: 3,
      active: true,
      next_send_on: "2099-06-28",
    } as const;
    const stopped = { ...recurrence, active: false, next_send_on: null };
    const status = "complete";
    const calls = renderRequest(
      {
        [`GET ${REQUEST}`]: [
          { status: 200, body: detail({ status, recurrence }) },
          { status: 200, body: detail({ status, recurrence: stopped }) },
        ],
        [`POST ${REQUEST}/stop-recurrence`]: { status: 200, body: detail() },
      },
      {},
    );
    const user = userEvent.setup();

    const section = await screen.findByRole("region", {
      name: "Repeats quarterly",
    });
    expect(section).toHaveTextContent("Next request to Acme Ltd: 28 Jun 2099.");
    await user.click(screen.getByRole("button", { name: "Stop repeating" }));
    await user.click(screen.getByRole("button", { name: "Stop repeating" }));

    expect(await screen.findByText("Quarterly (stopped)")).toBeVisible();
    expect(section).not.toBeInTheDocument();
    expect(calls.some((c) => c.route.endsWith("/stop-recurrence"))).toBe(true);
  });
});

describe("recurring requests page", () => {
  const item = {
    request_id: REQUEST_ID,
    title: "VAT: Jan-Mar 2027",
    client: { id: "c", display_name: "Acme Ltd" },
    every: "quarterly",
    next_send_on: "2099-06-28",
  };

  it("lists what repeats and stops one", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/requests/recurring": [
        { status: 200, body: { items: [item] } },
        { status: 200, body: { items: [] } },
      ],
      [`POST ${REQUEST}/stop-recurrence`]: { status: 200, body: detail() },
    });
    const user = userEvent.setup();
    renderWithStore(<RecurringList />);

    expect(await screen.findByText(/Next:/)).toHaveTextContent(
      "Acme Ltd · Quarterly · Next: 28 Jun 2099",
    );
    await user.click(
      screen.getByRole("button", { name: "Stop: VAT: Jan-Mar 2027" }),
    );
    expect(calls.some((c) => c.route.startsWith("POST"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Stop repeating" }));

    expect(await screen.findByText("Nothing repeats yet.")).toBeVisible();
    const notice = screen.getByText("VAT: Jan-Mar 2027 no longer repeats.");
    expect(document.activeElement).toContainElement(notice);
  });
});

describe("reminder defaults", () => {
  const firm = (reminders: object) => ({
    status: 200,
    body: { timezone: "Europe/London", reminder_defaults: reminders },
  });

  it("are saved by an owner", async () => {
    window.history.replaceState(null, "", "/settings?tab=reminders");
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": firm(REMINDERS),
      "PATCH /api/v1/firm": firm({ ...REMINDERS, enabled: false }),
    });
    const user = userEvent.setup();
    renderWithStore(<SettingsTabs />);

    await user.click(await screen.findByLabelText("Send reminders"));
    expect(screen.queryByLabelText("Every (days)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Reminder settings saved.")).toBeVisible();
    expect(
      calls.find((call) => call.route === "PATCH /api/v1/firm")?.body,
    ).toEqual({ reminder_defaults: { enabled: false } });
  });

  it("are read-only for staff", async () => {
    window.history.replaceState(null, "", "/settings?tab=reminders");
    stubApi({
      "GET /api/v1/auth/me": me("staff"),
      "GET /api/v1/firm": firm(REMINDERS),
    });
    renderWithStore(<SettingsTabs />);

    expect(await screen.findByLabelText("Every (days)")).toBeDisabled();
    expect(
      screen.queryByRole("button", { name: "Save changes" }),
    ).not.toBeInTheDocument();
  });
});
