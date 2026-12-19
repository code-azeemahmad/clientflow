import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SettingsTabs } from "@/components/settings/SettingsTabs";
import { StaffShell } from "@/components/staff/StaffShell";

import {
  clearCookies,
  problem,
  renderWithStore,
  router,
  stubApi,
} from "./support";

vi.mock("next/navigation", async () => {
  const support = await import("./support");
  return { ...support.nextNavigationMock, usePathname: () => "/settings" };
});

const OWNER_ID = "11111111-1111-4111-8111-111111111111";
const STAFF_ID = "22222222-2222-4222-8222-222222222222";

function me(role: "owner" | "staff" = "owner", isDemo = false) {
  return {
    status: 200,
    body: {
      user: {
        id: role === "owner" ? OWNER_ID : STAFF_ID,
        email: "sarah@example.com",
        full_name: "Sarah Smith",
      },
      firm: {
        id: "f",
        name: "Smith & Co",
        slug: "smith",
        country: "GB",
        timezone: "Europe/London",
      },
      role,
      plan: "trial",
      usage: { active_clients: 0, staff_users: 1, storage_bytes: 0 },
      is_demo: isDemo,
    },
  };
}

const SETTINGS = {
  status: 200,
  body: {
    id: "f",
    name: "Smith & Co",
    slug: "smith",
    country: "GB",
    timezone: "Europe/London",
    plan_code: "trial",
    is_demo: false,
    trial_ends_at: null,
    ai_enabled: true,
    ai_confidence_threshold: "0.80",
    retention_months: 12,
    reminder_defaults: {
      enabled: true,
      interval_days: 3,
      overdue_interval_days: 2,
      send_on_due_date: true,
      max_reminders: 6,
    },
  },
};

const MEMBERS = {
  status: 200,
  body: {
    items: [
      {
        user_id: OWNER_ID,
        full_name: "Sarah Smith",
        email: "sarah@example.com",
        role: "owner",
      },
      {
        user_id: STAFF_ID,
        full_name: "Tom Jones",
        email: "tom@example.com",
        role: "staff",
      },
    ],
  },
};

const NO_INVITES = { status: 200, body: { items: [] } };

function meCalls(calls: { route: string }[]) {
  return calls.filter((call) => call.route === "GET /api/v1/auth/me").length;
}

/** SettingsTabs takes its tab from the URL. */
function renderSettings(url: string) {
  window.history.replaceState(null, "", url);
  return renderWithStore(<SettingsTabs />);
}

beforeEach(() => {
  clearCookies();
  document.cookie = "cf_csrf=present; path=/";
  router.replace.mockReset();
  router.push.mockReset();
  window.history.replaceState(null, "", "/settings");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("StaffShell", () => {
  it("shows the firm, marks the current page and opens the user menu", async () => {
    stubApi({ "GET /api/v1/auth/me": me() });
    const user = userEvent.setup();
    renderWithStore(<StaffShell>page</StaffShell>);

    expect(await screen.findByText("page")).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Settings" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(
      within(nav).getByRole("link", { name: "Dashboard" }),
    ).not.toHaveAttribute("aria-current");

    const toggle = screen.getByRole("button", { name: /Sarah Smith/ });
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Smith & Co · Owner")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveFocus();
  });

  it("signs out and leaves with a full page load", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "POST /api/v1/auth/logout": { status: 204 },
    });
    const replace = vi.fn();
    vi.stubGlobal("location", { ...window.location, replace });
    const user = userEvent.setup();
    renderWithStore(<StaffShell>page</StaffShell>);

    await user.click(
      await screen.findByRole("button", { name: /Sarah Smith/ }),
    );
    await user.click(screen.getByRole("button", { name: "Sign out" }));

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/login?notice=signed_out"),
    );
    expect(calls.map((call) => call.route)).toContain(
      "POST /api/v1/auth/logout",
    );
    // No /auth/me refetch whose 401 would race this into "session expired".
    expect(meCalls(calls)).toBe(1);
  });

  it("stays put and says so when sign-out fails", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "POST /api/v1/auth/logout": problem(503, "unavailable"),
    });
    const replace = vi.fn();
    vi.stubGlobal("location", { ...window.location, replace });
    const user = userEvent.setup();
    renderWithStore(<StaffShell>page</StaffShell>);

    await user.click(
      await screen.findByRole("button", { name: /Sarah Smith/ }),
    );
    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We could not sign you out",
    );
    expect(replace).not.toHaveBeenCalled();
  });

  it("treats a session that had already ended as signed out", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "POST /api/v1/auth/logout": problem(401, "unauthenticated"),
    });
    const replace = vi.fn();
    vi.stubGlobal("location", { ...window.location, replace });
    const user = userEvent.setup();
    renderWithStore(<StaffShell>page</StaffShell>);

    await user.click(
      await screen.findByRole("button", { name: /Sarah Smith/ }),
    );
    await user.click(screen.getByRole("button", { name: "Sign out" }));

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/login?notice=signed_out"),
    );
  });

  it("closes the user menu on a click outside", async () => {
    stubApi({ "GET /api/v1/auth/me": me() });
    const user = userEvent.setup();
    renderWithStore(<StaffShell>page</StaffShell>);

    const toggle = await screen.findByRole("button", { name: /Sarah Smith/ });
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.mouseDown(screen.getByText("page"));

    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("shows the demo banner on demo workspaces", async () => {
    stubApi({ "GET /api/v1/auth/me": me("owner", true) });
    renderWithStore(<StaffShell>page</StaffShell>);

    expect(await screen.findByText(/synthetic data only/)).toBeInTheDocument();
  });
});

describe("Settings: practice tab", () => {
  it("sends only the changed fields and refreshes the firm name", async () => {
    const saved = {
      ...SETTINGS.body,
      name: "Smith & Partners",
      ai_confidence_threshold: "0.75",
    };
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": SETTINGS,
      "PATCH /api/v1/firm": { status: 200, body: saved },
    });
    const user = userEvent.setup();
    renderSettings("/settings");

    const name = await screen.findByLabelText("Practice name");
    await user.clear(name);
    await user.type(name, "Smith & Partners");
    const threshold = screen.getByLabelText("AI confidence threshold");
    await user.clear(threshold);
    await user.type(threshold, "0.75");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
    const patch = calls.find((call) => call.route === "PATCH /api/v1/firm");
    expect(patch?.body).toEqual({
      name: "Smith & Partners",
      ai_confidence_threshold: "0.75",
    });
    expect(patch?.csrf).toBe("present");
    await waitFor(() =>
      expect(
        calls.filter((call) => call.route === "GET /api/v1/auth/me").length,
      ).toBeGreaterThan(1),
    );
  });

  it("checks the limits before calling the API", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": SETTINGS,
    });
    const user = userEvent.setup();
    renderSettings("/settings");

    const retention = await screen.findByLabelText("Keep files for (months)");
    await user.clear(retention);
    await user.type(retention, "36");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(
      await screen.findByText("Keep files at most 24 months."),
    ).toBeInTheDocument();
    expect(calls.some((call) => call.route === "PATCH /api/v1/firm")).toBe(
      false,
    );
  });

  it("puts the API's field problems under the field", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": SETTINGS,
      "PATCH /api/v1/firm": problem(422, "validation_failed", "Invalid", [
        { field: "name", code: "invalid", message: "Use another name." },
      ]),
    });
    const user = userEvent.setup();
    renderSettings("/settings");

    const name = await screen.findByLabelText("Practice name");
    await user.type(name, " Ltd");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Use another name.")).toBeInTheDocument();
    expect(name).toHaveAttribute("aria-invalid", "true");
  });

  it("is read-only for staff", async () => {
    stubApi({
      "GET /api/v1/auth/me": me("staff"),
      "GET /api/v1/firm": SETTINGS,
    });
    renderSettings("/settings");

    expect(await screen.findByLabelText("Practice name")).toBeDisabled();
    expect(
      screen.getByText("Only owners can change these settings."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Save changes" }),
    ).not.toBeInTheDocument();
  });
});

describe("Settings: members tab", () => {
  it("switches tabs with the arrow keys and keeps the tab in the URL", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": SETTINGS,
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
    });
    const user = userEvent.setup();
    renderSettings("/settings");

    await user.click(await screen.findByRole("tab", { name: "Practice" }));
    await user.keyboard("{ArrowRight}");

    expect(screen.getByRole("tab", { name: "Members" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(window.location.search).toBe("?tab=members");
    expect(await screen.findByText("Tom Jones")).toBeInTheDocument();
  });

  it("opens on the tab named in the URL and moves with Home and End", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm": SETTINGS,
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    const members = await screen.findByRole("tab", { name: "Members" });
    const practice = screen.getByRole("tab", { name: "Practice" });
    expect(members).toHaveAttribute("aria-selected", "true");
    expect(members).toHaveAttribute("aria-controls");
    expect(practice).not.toHaveAttribute("aria-controls");

    members.focus();
    await user.keyboard("{Home}");
    expect(practice).toHaveAttribute("aria-selected", "true");
    expect(practice).toHaveFocus();
    expect(window.location.search).toBe("");
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Reminders" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("removes a member after an inline confirmation", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
      [`DELETE /api/v1/firm/members/${STAFF_ID}`]: { status: 204 },
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    await user.click(
      await screen.findByRole("button", { name: "Remove Tom Jones" }),
    );
    expect(calls.some((call) => call.route.startsWith("DELETE"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Remove" }));

    expect(
      await screen.findByText("Tom Jones was removed."),
    ).toBeInTheDocument();
    expect(
      calls.find(
        (call) => call.route === `DELETE /api/v1/firm/members/${STAFF_ID}`,
      )?.csrf,
    ).toBe("present");
    await waitFor(() => expect(meCalls(calls)).toBeGreaterThan(1)); // seat usage
  });

  it("starts the confirmation on Keep, which puts focus back", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    const trigger = await screen.findByRole("button", {
      name: "Remove Tom Jones",
    });
    await user.click(trigger);
    expect(
      screen.getByRole("group", { name: "Remove Tom Jones?" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Keep" })).toHaveFocus();
    await user.keyboard("{Enter}");

    expect(
      screen.queryByRole("group", { name: "Remove Tom Jones?" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Remove Tom Jones" }),
    ).toHaveFocus();
    expect(calls.some((call) => call.route.startsWith("DELETE"))).toBe(false);
  });

  it("signs out with a full page load after leaving", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
      [`DELETE /api/v1/firm/members/${OWNER_ID}`]: { status: 204 },
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");
    // After the URL is set: the stub copies location as it is now.
    const replace = vi.fn();
    vi.stubGlobal("location", { ...window.location, replace });

    await user.click(
      await screen.findByRole("button", { name: "Leave this practice" }),
    );
    await user.click(screen.getByRole("button", { name: "Leave" }));

    await waitFor(() =>
      expect(replace).toHaveBeenCalledWith("/login?notice=signed_out"),
    );
    // No /auth/me refetch to race the redirect into "session expired".
    expect(meCalls(calls)).toBe(1);
  });

  it("explains why the last owner cannot leave", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
      [`DELETE /api/v1/firm/members/${OWNER_ID}`]: problem(
        409,
        "conflict",
        "A firm needs at least one owner.",
      ),
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    await user.click(
      await screen.findByRole("button", { name: "Leave this practice" }),
    );
    await user.click(screen.getByRole("button", { name: "Leave" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A firm needs at least one owner.",
    );
  });

  it("shows staff the members without actions or invitations", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me("staff"),
      "GET /api/v1/firm/members": MEMBERS,
    });
    renderSettings("/settings?tab=members");

    expect(await screen.findByText("Tom Jones")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Remove/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Invitations" }),
    ).not.toBeInTheDocument();
    expect(
      calls.some((call) => call.route === "GET /api/v1/firm/invites"),
    ).toBe(false);
  });
});

describe("Settings: invitations", () => {
  const PENDING = {
    status: 200,
    body: {
      items: [
        {
          id: "33333333-3333-4333-8333-333333333333",
          email: "new@example.com",
          role: "staff",
          invited_by_name: "Sarah Smith",
          created_at: "2026-12-15T10:00:00Z",
          expires_at: "2026-12-22T10:00:00Z",
        },
      ],
    },
  };

  it("sends an invitation and lists it", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": [NO_INVITES, PENDING],
      "POST /api/v1/firm/invites": {
        status: 201,
        body: {
          email: "new@example.com",
          role: "staff",
          expires_at: "2026-12-22T10:00:00Z",
        },
      },
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    expect(
      await screen.findByText("No pending invitations."),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Email"), "new@example.com");
    await user.click(screen.getByRole("button", { name: "Send invitation" }));

    expect(
      await screen.findByText(/Invitation sent to new@example.com/),
    ).toHaveTextContent("22 Dec 2026");
    const list = await screen.findByRole("list", {
      name: "Pending invitations",
    });
    expect(
      within(list).getByText(/invited by Sarah Smith/),
    ).toBeInTheDocument();
    expect(
      calls.find((call) => call.route === "POST /api/v1/firm/invites")?.body,
    ).toEqual({
      email: "new@example.com",
      role: "staff",
    });
  });

  it("explains a full plan", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
      "POST /api/v1/firm/invites": {
        status: 402,
        body: { ...problem(402, "plan_limit_exceeded").body, limit: 2 },
      },
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    await user.type(await screen.findByLabelText("Email"), "third@example.com");
    await user.click(screen.getByRole("button", { name: "Send invitation" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your plan has 2 seats",
    );
  });

  it("says when the person is already in the practice", async () => {
    stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
      "POST /api/v1/firm/invites": problem(
        409,
        "conflict",
        "That person is already a member.",
      ),
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    await user.type(await screen.findByLabelText("Email"), "tom@example.com");
    await user.click(screen.getByRole("button", { name: "Send invitation" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That person is already a member.",
    );
  });

  it("has no invite form in the demo workspace", async () => {
    stubApi({
      "GET /api/v1/auth/me": me("owner", true),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": NO_INVITES,
    });
    renderSettings("/settings?tab=members");

    expect(
      await screen.findByText("The demo workspace cannot invite people."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Send invitation" }),
    ).not.toBeInTheDocument();
  });

  it("cancels a pending invitation", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/me": me(),
      "GET /api/v1/firm/members": MEMBERS,
      "GET /api/v1/firm/invites": [PENDING, NO_INVITES],
      "DELETE /api/v1/firm/invites/33333333-3333-4333-8333-333333333333": {
        status: 204,
      },
    });
    const user = userEvent.setup();
    renderSettings("/settings?tab=members");

    await user.click(
      await screen.findByRole("button", {
        name: "Cancel the invitation to new@example.com",
      }),
    );

    expect(
      await screen.findByText(
        "The invitation to new@example.com was cancelled.",
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("No pending invitations."),
    ).toBeInTheDocument();
    expect(
      calls.find((call) =>
        call.route.startsWith("DELETE /api/v1/firm/invites/"),
      )?.csrf,
    ).toBe("present");
    await waitFor(() => expect(meCalls(calls)).toBeGreaterThan(1)); // seat usage
  });
});
