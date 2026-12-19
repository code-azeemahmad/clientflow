import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ArchiveClient } from "@/components/clients/ArchiveClient";
import { Dashboard } from "@/components/dashboard/Dashboard";
import { RequestDetailView } from "@/components/requests/RequestDetailView";
import { RequestWizard } from "@/components/requests/wizard/RequestWizard";
import { TemplateEditor } from "@/components/templates/TemplateEditor";
import type { ClientOut, RequestDetail } from "@/lib/api/generated";

import {
  problem,
  renderWithStore,
  router,
  stubApi,
  type FakeResponse,
} from "./support";

vi.mock("next/navigation", async () => {
  const support = await import("./support");
  return { ...support.nextNavigationMock, usePathname: () => "/dashboard" };
});

const USER_ID = "11111111-1111-4111-8111-111111111111";
const CLIENT_ID = "33333333-3333-4333-8333-333333333333";
const TEMPLATE_ID = "44444444-4444-4444-8444-444444444444";
const REQUEST_ID = "55555555-5555-4555-8555-555555555555";
const ITEM_ID = "66666666-6666-4666-8666-666666666666";

const ME = {
  status: 200,
  body: {
    user: { id: USER_ID, email: "sarah@example.com", full_name: "Sarah Smith" },
    firm: {
      id: "f",
      name: "Smith & Co",
      slug: "smith",
      country: "GB",
      timezone: "Europe/London",
    },
    role: "owner",
    plan: "trial",
    usage: { active_clients: 0, staff_users: 1, storage_bytes: 0 },
    is_demo: false,
  },
};
const MEMBERS = {
  status: 200,
  body: {
    items: [
      {
        user_id: USER_ID,
        full_name: "Sarah Smith",
        email: "s@example.com",
        role: "owner",
      },
    ],
  },
};
const DOC_TYPES = {
  status: 200,
  body: {
    items: [
      { code: "bank_statement", label: "Bank statement", country: null },
      { code: "other", label: "Other", country: null },
    ],
  },
};
const CLIENT: ClientOut = {
  id: CLIENT_ID,
  display_name: "Acme Ltd",
  email: "acme@example.com",
  email_status: "ok",
  phone: null,
  external_ref: null,
  notes: null,
  secondary_names: [],
  archived_at: null,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
};

function detail(
  itemStatus: RequestDetail["items"][number]["status"],
): RequestDetail {
  return {
    request: {
      id: REQUEST_ID,
      client: { id: CLIENT_ID, display_name: "Acme Ltd" },
      title: "Q1 bookkeeping",
      status: "in_progress",
      overdue: false,
      due_date: "2027-01-14",
      period_start: null,
      period_end: null,
      progress: { done: 0, total: 1 },
      assigned_user_id: USER_ID,
      created_by: USER_ID,
      reminders: { enabled: true, interval_days: 3 },
      reminder_count: 0,
      next_reminder_at: null,
      recurrence: null,
      sent_at: "2026-12-10T10:00:00Z",
      completed_at: null,
      cancelled_at: null,
      created_at: "2026-12-10T10:00:00Z",
      updated_at: "2026-12-10T10:00:00Z",
    },
    items: [
      {
        id: ITEM_ID,
        title: "Bank statements",
        help_text: null,
        expected_doc_type: "bank_statement",
        required: true,
        allow_multiple: true,
        position: 0,
        status: itemStatus,
        status_note: null,
        reviewed_by: null,
        reviewed_at: null,
      },
    ],
    uploads: [],
    emails: [],
  };
}

beforeEach(() => {
  router.push.mockReset();
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("dashboard", () => {
  it("shows the counts and the requests that need attention", async () => {
    stubApi({
      "GET /api/v1/auth/me": ME,
      "GET /api/v1/dashboard/summary": {
        status: 200,
        body: {
          open: 4,
          overdue: 1,
          due_7d: 2,
          awaiting_review: 3,
          completion_pct: null,
        },
      },
      "GET /api/v1/requests": [
        {
          status: 200,
          body: {
            items: [
              {
                id: REQUEST_ID,
                client: { id: CLIENT_ID, display_name: "Acme Ltd" },
                title: "Q1 bookkeeping",
                due_date: "2026-12-10",
                status: "sent",
                overdue: true,
                progress: { done: 1, total: 4 },
                assigned_user_id: null,
              },
            ],
            next_cursor: null,
          },
        },
        { status: 200, body: { items: [], next_cursor: null } },
      ],
    });

    renderWithStore(<Dashboard />);

    expect(await screen.findByText(/^4 open requests/)).toBeInTheDocument();
    const overdue = screen
      .getByText("Overdue", { selector: "dt" })
      .closest("div");
    if (!overdue) throw new Error("no Overdue card");
    expect(within(overdue).getByText("1")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument(); // no completion yet
    const table = await screen.findByRole("table");
    expect(
      within(table).getByRole("link", { name: "Q1 bookkeeping" }),
    ).toHaveAttribute("href", `/requests/${REQUEST_ID}`);
    expect(within(table).getByText("Overdue")).toBeInTheDocument();
  });
});

describe("request detail review", () => {
  function stubDetail(after: RequestDetail) {
    return stubApi({
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/doc-types": DOC_TYPES,
      [`GET /api/v1/requests/${REQUEST_ID}`]: [
        { status: 200, body: detail("received") },
        { status: 200, body: after },
      ],
      [`PATCH /api/v1/requests/${REQUEST_ID}/items/${ITEM_ID}`]: {
        status: 200,
        body: after,
      },
    });
  }

  it("offers accept and reject for a received document", async () => {
    stubDetail(detail("accepted"));
    renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

    expect(
      await screen.findByRole("button", { name: "Accept: Bank statements" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reject: Bank statements" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Mark not needed/ }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("To review")).toBeInTheDocument();
  });

  it("asks for a note before rejecting and sends it", async () => {
    const calls = stubDetail({
      ...detail("rejected"),
      items: [
        { ...detail("rejected").items[0], status_note: "Send March too." },
      ],
    });
    const user = userEvent.setup();
    renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

    await user.click(
      await screen.findByRole("button", { name: "Reject: Bank statements" }),
    );
    await user.click(screen.getByRole("button", { name: "Reject" }));
    expect(
      screen.getByText("Tell the client what to send instead."),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("What should the client send instead?"),
    ).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((call) => call.route.startsWith("PATCH"))).toBe(false);

    await user.type(
      screen.getByLabelText("What should the client send instead?"),
      "Send March too.",
    );
    await user.click(screen.getByRole("button", { name: "Reject" }));

    await waitFor(() =>
      expect(
        calls.find((call) => call.route.startsWith("PATCH"))?.body,
      ).toEqual({
        status: "rejected",
        status_note: "Send March too.",
      }),
    );
    expect(await screen.findByText("Needs replacing")).toBeInTheDocument();
    expect(screen.getByText("Send March too.")).toBeInTheDocument();
  });

  it("shows a missing request as not found", async () => {
    stubApi({
      "GET /api/v1/firm/members": MEMBERS,
      [`GET /api/v1/requests/${REQUEST_ID}`]: problem(404, "not_found"),
    });
    renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

    expect(
      await screen.findByText("We couldn't find this request"),
    ).toBeInTheDocument();
  });
});

describe("archive client", () => {
  it("offers to cancel open requests when the API refuses", async () => {
    const calls = stubApi({
      [`POST /api/v1/clients/${CLIENT_ID}/archive`]: [
        problem(409, "client_has_open_requests"),
        {
          status: 200,
          body: { ...CLIENT, archived_at: "2026-12-15T10:00:00Z" },
        },
      ],
    });
    const user = userEvent.setup();
    renderWithStore(<ArchiveClient client={CLIENT} />);

    await user.click(screen.getByRole("button", { name: "Archive Acme Ltd" }));
    await user.click(screen.getByRole("button", { name: "Archive" }));
    await user.click(
      await screen.findByRole("button", {
        name: "Cancel open requests and archive",
      }),
    );

    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls.map((call) => call.body)).toEqual([
      { cancel_open_requests: false },
      { cancel_open_requests: true },
    ]);
  });
});

describe("template editor", () => {
  it("creates a template with its checklist", async () => {
    const calls = stubApi({
      "GET /api/v1/doc-types": DOC_TYPES,
      "POST /api/v1/templates": {
        status: 201,
        body: { id: TEMPLATE_ID },
      },
    });
    const user = userEvent.setup();
    renderWithStore(<TemplateEditor />);

    await user.type(screen.getByLabelText("Name"), "Payroll");
    await user.type(screen.getByLabelText("What you need"), "P60");
    await screen.findByRole("option", { name: "Bank statement" });
    await user.selectOptions(
      screen.getByLabelText("Document type"),
      "bank_statement",
    );
    await user.click(screen.getByRole("button", { name: "Create template" }));

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(`/templates/${TEMPLATE_ID}`),
    );
    expect(
      calls.find((call) => call.route === "POST /api/v1/templates")?.body,
    ).toEqual({
      name: "Payroll",
      description: null,
      default_recurrence: "none",
      items: [
        {
          title: "P60",
          help_text: null,
          expected_doc_type: "bank_statement",
          required: true,
          allow_multiple: true,
        },
      ],
    });
  });

  it("shows an item error from the API on that item", async () => {
    stubApi({
      "GET /api/v1/doc-types": DOC_TYPES,
      "POST /api/v1/templates": problem(
        422,
        "validation_failed",
        "Check the form",
        [
          {
            field: "items.0.title",
            code: "links_not_allowed",
            message: "Links are not allowed",
          },
        ],
      ),
    });
    const user = userEvent.setup();
    renderWithStore(<TemplateEditor />);

    await user.type(screen.getByLabelText("Name"), "Payroll");
    await user.type(screen.getByLabelText("What you need"), "see example.com");
    await user.click(screen.getByRole("button", { name: "Create template" }));

    expect(
      await screen.findByText("Links are not allowed"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("What you need")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });
});

const SECOND_ITEM_ID = "77777777-7777-4777-8777-777777777777";

function twoItems(): RequestDetail {
  const base = detail("missing");
  const first = base.items[0];
  if (!first) throw new Error("detail() has an item");
  return {
    ...base,
    items: [
      first,
      { ...first, id: SECOND_ITEM_ID, title: "Receipts", position: 1 },
    ],
  };
}

describe("request detail checklist edits", () => {
  it("moves an item down with its position and announces it", async () => {
    const calls = stubApi({
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/doc-types": DOC_TYPES,
      [`GET /api/v1/requests/${REQUEST_ID}`]: { status: 200, body: twoItems() },
      [`PATCH /api/v1/requests/${REQUEST_ID}/items/${ITEM_ID}`]: {
        status: 200,
        body: twoItems(),
      },
    });
    const user = userEvent.setup();
    renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

    expect(
      await screen.findByRole("button", { name: "Move Bank statements up" }),
    ).toBeDisabled();
    await user.click(
      screen.getByRole("button", { name: "Move Bank statements down" }),
    );

    await waitFor(() =>
      expect(
        calls.find((call) => call.route.startsWith("PATCH"))?.body,
      ).toEqual({
        position: 1,
      }),
    );
    expect(
      await screen.findByText("Bank statements moved to position 2 of 2."),
    ).toBeInTheDocument();
  });

  it("cancels the request after confirming", async () => {
    const cancelled = {
      ...twoItems(),
      request: { ...twoItems().request, status: "cancelled" as const },
    };
    const calls = stubApi({
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/doc-types": DOC_TYPES,
      [`GET /api/v1/requests/${REQUEST_ID}`]: [
        { status: 200, body: twoItems() },
        { status: 200, body: cancelled },
      ],
      [`POST /api/v1/requests/${REQUEST_ID}/cancel`]: {
        status: 200,
        body: cancelled,
      },
    });
    const user = userEvent.setup();
    renderWithStore(<RequestDetailView requestId={REQUEST_ID} />);

    await user.click(
      await screen.findByRole("button", { name: "Cancel request" }),
    );
    const confirm = within(
      screen.getByRole("group", { name: "Cancel Q1 bookkeeping?" }),
    ).getByRole("button", { name: "Cancel request" });
    expect(confirm).toHaveFocus();
    await user.click(confirm);

    await waitFor(() =>
      expect(calls.some((call) => call.route.endsWith("/cancel"))).toBe(true),
    );
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Move/ }),
    ).not.toBeInTheDocument();
  });
});

function wizardRoutes(overrides: Record<string, unknown> = {}) {
  return {
    "GET /api/v1/auth/me": ME,
    [`GET /api/v1/clients/${CLIENT_ID}`]: {
      status: 200,
      body: { client: CLIENT, requests: [] },
    },
    "GET /api/v1/clients": {
      status: 200,
      body: {
        items: [
          {
            id: CLIENT_ID,
            display_name: "Acme Ltd",
            email: "acme@example.com",
            email_status: "ok",
            open_requests: 0,
          },
        ],
        next_cursor: null,
      },
    },
    "GET /api/v1/templates": {
      status: 200,
      body: {
        items: [
          {
            id: TEMPLATE_ID,
            name: "UK year-end",
            description: null,
            default_recurrence: "annual",
            is_archived: false,
            item_count: 8,
            updated_at: "2026-12-01T10:00:00Z",
          },
        ],
      },
    },
    "GET /api/v1/doc-types": DOC_TYPES,
    "GET /api/v1/firm/members": MEMBERS,
    "POST /api/v1/requests": { status: 201, body: detail("missing") },
    "GET /api/v1/firm": {
      status: 200,
      body: {
        timezone: "Europe/London",
        reminder_defaults: { enabled: true, interval_days: 5 },
      },
    },
    ...overrides,
  } as Record<string, FakeResponse | FakeResponse[]>;
}

describe("new request wizard", () => {
  it("creates a draft from a template for the client in the link", async () => {
    window.history.replaceState(null, "", `/requests/new?client=${CLIENT_ID}`);
    const calls = stubApi(wizardRoutes());
    const user = userEvent.setup();
    renderWithStore(<RequestWizard />);

    expect(await screen.findByText(/^Selected:/)).toHaveTextContent("Acme Ltd");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Choose a template.")).toBeInTheDocument();
    await screen.findByRole("option", { name: "UK year-end (8 items)" });
    await user.selectOptions(screen.getByLabelText("Template"), TEMPLATE_ID);
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByLabelText("Title")).toHaveValue("UK year-end"); // suggested
    await user.click(screen.getByRole("button", { name: "Continue" }));
    // The template repeats every year: a period is needed, and the due date must follow it.
    expect(
      await screen.findByText("Enter when the first period starts."),
    ).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Repeats"), "none");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Check and create")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save as draft" }));

    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(`/requests/${REQUEST_ID}`),
    );
    const body = calls.find((call) => call.route === "POST /api/v1/requests")
      ?.body as Record<string, unknown>;
    expect(body).toMatchObject({
      client_id: CLIENT_ID,
      template_id: TEMPLATE_ID,
      title: "UK year-end",
      assigned_user_id: null,
      reminders: { enabled: true, interval_days: 5 }, // the practice's default
      recurrence: null,
      send_now: false,
    });
    expect(body).not.toHaveProperty("items");
  });
});

describe("new request wizard, problems", () => {
  async function reachReview(user: ReturnType<typeof userEvent.setup>) {
    await screen.findByText(/^Selected:/);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByRole("option", { name: "UK year-end (8 items)" });
    await user.selectOptions(screen.getByLabelText("Template"), TEMPLATE_ID);
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await user.selectOptions(screen.getByLabelText("Repeats"), "none");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await screen.findByText("Check and create");
  }

  it("opens the step with the API's field error", async () => {
    window.history.replaceState(null, "", `/requests/new?client=${CLIENT_ID}`);
    stubApi(
      wizardRoutes({
        "POST /api/v1/requests": problem(422, "validation_failed", "Check", [
          {
            field: "due_date",
            code: "due_date_too_far",
            message: "Due within 2 years",
          },
        ]),
      }),
    );
    const user = userEvent.setup();
    renderWithStore(<RequestWizard />);
    await reachReview(user);

    await user.click(screen.getByRole("button", { name: "Create and send" }));

    expect(await screen.findByText("Due within 2 years")).toBeInTheDocument();
    expect(screen.getByText("Step 3 of 4: Dates and reminders")).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Some answers need another look.",
    );
    expect(router.push).not.toHaveBeenCalled();
  });

  it("creates nothing past a daily limit, and offers the draft", async () => {
    window.history.replaceState(null, "", `/requests/new?client=${CLIENT_ID}`);
    const calls = stubApi(
      wizardRoutes({
        "POST /api/v1/requests": [
          problem(429, "rate_limited"),
          { status: 201, body: detail("missing") },
        ],
      }),
    );
    const user = userEvent.setup();
    renderWithStore(<RequestWizard />);
    await reachReview(user);

    await user.click(screen.getByRole("button", { name: "Create and send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /A daily limit is reached.*Save it as a draft/,
    );
    await user.click(screen.getByRole("button", { name: "Save as draft" }));

    await waitFor(() => expect(router.push).toHaveBeenCalled());
    const sent = calls
      .filter((call) => call.route === "POST /api/v1/requests")
      .map((call) => (call.body as { send_now: boolean }).send_now);
    expect(sent).toEqual([true, false]);
  });

  it("does not send on a double click that started on the step before", async () => {
    window.history.replaceState(null, "", `/requests/new?client=${CLIENT_ID}`);
    const calls = stubApi(wizardRoutes());
    const user = userEvent.setup();
    renderWithStore(<RequestWizard />);
    await reachReview(user);

    const send = screen.getByRole("button", { name: "Create and send" });
    fireEvent.click(send, { detail: 2 });
    expect(calls.some((call) => call.route.startsWith("POST"))).toBe(false);

    fireEvent.click(send, { detail: 1 });
    await waitFor(() => expect(router.push).toHaveBeenCalled());
  });

  it("drops an archived client named in the link", async () => {
    window.history.replaceState(null, "", `/requests/new?client=${CLIENT_ID}`);
    stubApi(
      wizardRoutes({
        [`GET /api/v1/clients/${CLIENT_ID}`]: {
          status: 200,
          body: {
            client: { ...CLIENT, archived_at: "2026-12-01T10:00:00Z" },
            requests: [],
          },
        },
      }),
    );
    const user = userEvent.setup();
    renderWithStore(<RequestWizard />);

    expect(
      await screen.findByText(/The client in the link can.t receive requests/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("Choose a client.")).toBeInTheDocument();
  });
});
