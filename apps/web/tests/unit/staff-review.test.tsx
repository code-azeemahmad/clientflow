import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AiCheck } from "@/components/requests/AiCheck";
import { ReviewQueue } from "@/components/review/ReviewQueue";
import type {
  AiCheckOut,
  ReviewQueueItem,
  UploadOut,
} from "@/lib/api/generated";
import { aiReasons } from "@/lib/requests/aiCheck";

import { problem, renderWithStore, stubApi, type Routes } from "./support";

vi.mock(
  "next/navigation",
  async () => (await import("./support")).nextNavigationMock,
);

const QUEUE = "GET /api/v1/review-queue";
const ok = (body: unknown) => ({ status: 200, body });
const LABELS = new Map([
  ["bank_statement", "Bank statement"],
  ["payslip", "Payslip"],
]);
const BASE: Routes = {
  "GET /api/v1/auth/me": problem(503, "unavailable"), // only the time zone comes from it
  "GET /api/v1/firm": ok({ ai_enabled: true }),
  "GET /api/v1/doc-types": ok({
    items: [...LABELS].map(([code, label]) => ({ code, label })),
  }),
};

function check(overrides: Partial<AiCheckOut> = {}): AiCheckOut {
  return {
    decision: "verified",
    reason_codes: [],
    doc_type: "bank_statement",
    period_start: null,
    period_end: null,
    document_year: 2026,
    is_legible: true,
    confidence: 0.97,
    name_match_score: null,
    checked_at: "2026-12-18T10:02:00Z",
    ...overrides,
  };
}

const WRONG_TYPE = check({
  decision: "mismatch",
  reason_codes: ["wrong_type"],
  doc_type: "payslip",
});

function entry(
  id: string,
  title: string,
  ai: AiCheckOut | null = check(),
  overrides: Partial<ReviewQueueItem> = {},
): ReviewQueueItem {
  return {
    client: { id: "client", display_name: "Acme Ltd" },
    request: {
      id: "request",
      title: "Q1 records",
      due_date: "2027-01-14",
      period_start: "2026-10-01",
      period_end: "2026-12-31",
    },
    item: {
      id,
      title,
      status: "received",
      help_text: null,
      expected_doc_type: "bank_statement",
      required: true,
      allow_multiple: false,
      position: 0,
      status_note: null,
      reviewed_by: null,
      reviewed_at: null,
    },
    uploads: [upload(`file-${id}`, ai)],
    has_problem: ai?.decision === "mismatch",
    waiting_since: "2026-12-18T10:00:00Z",
    ...overrides,
  };
}

function upload(id: string, ai: AiCheckOut | null): UploadOut {
  return {
    id,
    item_id: "bank",
    filename: `${id}.pdf`,
    status: "clean",
    content_type: "application/pdf",
    size_bytes: 2048,
    page_count: 2,
    uploaded_by_kind: "client",
    created_at: "2026-12-18T10:00:00Z",
    scanned_at: "2026-12-18T10:01:00Z",
    ai_check: ai,
  };
}

const page = (...items: ReviewQueueItem[]) => ok({ items, next_cursor: null });
const patch = (id: string) => `PATCH /api/v1/requests/request/items/${id}`;
const shown = (title: string) =>
  screen.findByRole("heading", { name: title, level: 2 });

/** Keys decide only half a second after an item opens. */
const settle = () =>
  act(() => new Promise<void>((resolve) => setTimeout(resolve, 550)));

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("what the AI check found", () => {
  it("is said in plain words, each sentence once", () => {
    const reasons = (ai: Partial<AiCheckOut>) =>
      aiReasons(check(ai), "bank_statement", LABELS);

    expect(
      reasons({ reason_codes: ["wrong_type"], doc_type: "payslip" }),
    ).toEqual(["Looks like “Payslip”, not “Bank statement”."]);
    expect(
      reasons({ reason_codes: ["wrong_type"], doc_type: "other" }),
    ).toEqual(["Doesn't look like “Bank statement”."]);
    expect(
      reasons({
        reason_codes: ["wrong_period"],
        period_start: "2023-01-01",
        period_end: "2023-03-31",
      }),
    ).toEqual(["Covers 1 Jan 2023 to 31 Mar 2023, not the period asked for."]);
    // Rounded down: never "80% sure" for something below the 80% limit.
    expect(
      reasons({ reason_codes: ["low_confidence"], confidence: 0.799 }),
    ).toEqual(["The check is only 79% sure."]);
    expect(
      reasons({ reason_codes: ["check_failed", "provider_unavailable"] }),
    ).toEqual(["The check didn't work this time."]);
  });

  const AGAIN = "POST /api/v1/uploads/file/revalidate";
  function renderCheck(
    ai: AiCheckOut | null,
    routes: Routes,
    options: { closed?: boolean; scannedAt?: string } = {},
  ) {
    const calls = stubApi({ ...BASE, ...routes });
    const refresh = vi.fn();
    const file = {
      ...upload("file", ai),
      ...(options.scannedAt ? { scanned_at: options.scannedAt } : {}),
    };
    const ui = (value: UploadOut) => (
      <AiCheck
        upload={value}
        item={entry("bank", "Bank").item}
        closed={options.closed ?? false}
        refresh={refresh}
      />
    );
    const view = renderWithStore(ui(file));
    return { calls, refresh, file, ...view };
  }

  it("waits for a new result, then says the earlier one stays", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { refresh } = renderCheck(WRONG_TYPE, {
      [AGAIN]: { status: 202, body: { status: "queued", upload_id: "file" } },
    });
    expect(await screen.findByText(/Looks like “Payslip”/)).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();

    const button = screen.getByRole("button", { name: "Check file.pdf again" });
    await act(async () => button.click());
    expect(await screen.findByText("Checking…")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(8_500));
    expect(refresh.mock.calls.length).toBeGreaterThanOrEqual(2);

    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(screen.getByText(/The earlier one stays/)).toBeInTheDocument();
    expect(screen.getByText("Check this")).toBeInTheDocument();
    const before = refresh.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(20_000));
    expect(refresh).toHaveBeenCalledTimes(before); // it stops asking
  });

  it("offers a check for a file without a result, and explains the limits", async () => {
    const { refresh } = renderCheck(null, {
      [AGAIN]: [
        problem(429, "rate_limited"),
        problem(409, "demo_ai_limit", "They are used up."),
      ],
    });
    expect(screen.getByText("Not checked")).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Check file.pdf again" });
    await userEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /hourly and a daily limit/,
    );
    await userEvent.click(button);
    expect(await screen.findByText("They are used up.")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
  });

  it("stops waiting even if the page passes a new refresh every time", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stubApi({
      ...BASE,
      [AGAIN]: { status: 202, body: { status: "queued", upload_id: "file" } },
    });
    const refresh = vi.fn();
    function Page() {
      const [, setTurn] = useState(0);
      return (
        <AiCheck
          upload={upload("file", WRONG_TYPE)}
          item={entry("bank", "Bank").item}
          closed={false}
          refresh={() => {
            refresh();
            setTurn((turn) => turn + 1);
          }}
        />
      );
    }
    renderWithStore(<Page />);
    const button = screen.getByRole("button", { name: "Check file.pdf again" });
    await act(async () => button.click());
    expect(await screen.findByText("Checking…")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(61_000));
    expect(screen.getByText(/The earlier one stays/)).toBeInTheDocument();
    expect(refresh.mock.calls.length).toBeGreaterThan(5);
  });

  it("shows a file scanned just now as being checked", () => {
    renderCheck(null, {}, { scannedAt: new Date().toISOString() });
    expect(screen.getByText("Checking…")).toBeInTheDocument();
  });

  it("is read only on a closed request, and absent when checks are off", async () => {
    const { unmount } = renderCheck(WRONG_TYPE, {}, { closed: true });
    expect(screen.getByText("Check this")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    unmount();

    renderCheck(null, { "GET /api/v1/firm": ok({ ai_enabled: false }) });
    await waitFor(() =>
      expect(screen.queryByText("AI check:")).not.toBeInTheDocument(),
    );
  });
});

describe("review queue", () => {
  it("lists what waits, worst result first, and opens the first", async () => {
    stubApi({
      ...BASE,
      [QUEUE]: page(entry("a", "March", WRONG_TYPE), entry("b", "April")),
    });
    renderWithStore(<ReviewQueue />);

    expect(await shown("March")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Waiting for review" });
    const rows = within(list).getAllByRole("button");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveAttribute("aria-current", "true");
    expect(rows[0]).toHaveTextContent("Check this");
    expect(rows[1]).toHaveTextContent("To review");
    expect(
      screen.getByRole("button", { name: /^Preview file-a.pdf/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Q1 records" })).toHaveAttribute(
      "href",
      "/requests/request",
    );

    await userEvent.click(within(list).getByRole("button", { name: /^April/ }));
    expect(await shown("April")).toBeInTheDocument();
  });

  it("moves, accepts and rejects from the keyboard", async () => {
    const [a, b, c] = [entry("a", "A"), entry("b", "B"), entry("c", "C")];
    const calls = stubApi({
      ...BASE,
      [QUEUE]: [page(a, b, c), page(a, c), page(a)],
      [patch("b")]: ok({}),
      [patch("c")]: ok({}),
    });
    renderWithStore(<ReviewQueue />);
    await shown("A");

    await userEvent.keyboard("k"); // already at the top
    await userEvent.keyboard("j");
    expect(await shown("B")).toBeInTheDocument();
    expect(screen.getByText("B, Acme Ltd, 2 of 3")).toBeInTheDocument();

    await settle();
    await userEvent.keyboard("a");
    expect(await shown("C")).toBeInTheDocument(); // the one that took its place
    expect(
      screen.getByRole("region", { name: "Selected item: C" }),
    ).toHaveFocus();
    expect(calls.find((call) => call.route === patch("b"))?.body).toEqual({
      status: "accepted",
    });

    await userEvent.keyboard("a"); // a second press meant for B
    await settle();
    await userEvent.keyboard("r");
    const note = await screen.findByLabelText(/What should the client send/);
    expect(note).toHaveValue(""); // the "r" itself is not typed
    await userEvent.type(note, "Send a jar"); // letters are text now
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await shown("A")).toBeInTheDocument();
    expect(calls.find((call) => call.route === patch("c"))?.body).toEqual({
      status: "rejected",
      status_note: "Send a jar",
    });
    expect(calls.filter((call) => call.route.startsWith("PATCH"))).toHaveLength(
      2,
    );
  });

  it("does not let a second click decide the item that slid in", async () => {
    const calls = stubApi({
      ...BASE,
      [QUEUE]: [page(entry("a", "A"), entry("b", "B")), page(entry("b", "B"))],
      [patch("a")]: ok({}),
      [patch("b")]: ok({}),
    });
    renderWithStore(<ReviewQueue />);
    await shown("A");
    await settle();
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(await shown("B")).toBeInTheDocument();

    const next = screen.getByRole("button", { name: "Accept" });
    expect(next).toBeDisabled();
    await userEvent.click(next);

    expect(calls.some((call) => call.route === patch("b"))).toBe(false);
    await waitFor(() => expect(next).toBeEnabled());
  });

  it("has shortcuts that can be turned off, and stay off", async () => {
    const calls = stubApi({ ...BASE, [QUEUE]: page(entry("a", "A")) });
    const { unmount } = renderWithStore(<ReviewQueue />);
    await shown("A");
    await userEvent.click(screen.getByLabelText(/^Keyboard shortcuts/));
    await settle();
    await userEvent.keyboard("a");
    unmount();

    renderWithStore(<ReviewQueue />);
    await shown("A");
    expect(screen.getByLabelText(/^Keyboard shortcuts/)).not.toBeChecked();
    await settle();
    await userEvent.keyboard("a");
    expect(calls.some((call) => call.route.startsWith("PATCH"))).toBe(false);
  });

  it("leaves browser shortcuts alone", async () => {
    const calls = stubApi({ ...BASE, [QUEUE]: page(entry("a", "A")) });
    renderWithStore(<ReviewQueue />);
    await shown("A");
    await settle();
    await userEvent.keyboard("{Control>}a{/Control}");
    expect(calls.some((call) => call.route.startsWith("PATCH"))).toBe(false);
  });

  it("keeps the open item when a refresh puts another on top", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls = stubApi({
      ...BASE,
      [QUEUE]: [
        page(entry("a", "A")),
        page(entry("new", "New", WRONG_TYPE), entry("a", "A")),
      ],
    });
    renderWithStore(<ReviewQueue />);
    await shown("A");
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    await waitFor(() =>
      expect(calls.filter((call) => call.route === QUEUE)).toHaveLength(2),
    );
    expect(await screen.findByText("New")).toBeInTheDocument();
    expect(await shown("A")).toBeInTheDocument();
  });

  describe("when the open item changes under the person", () => {
    /** Opens A, then lets the 30 s refresh answer with `next`. */
    async function open(next: ReturnType<typeof page>) {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const calls = stubApi({
        ...BASE,
        [QUEUE]: [page(entry("a", "A"), entry("b", "B")), next],
        [patch("b")]: ok({}),
      });
      renderWithStore(<ReviewQueue />);
      await shown("A");
      await act(() => vi.advanceTimersByTimeAsync(600)); // settled
      const writes = () =>
        calls.filter((call) => call.route.startsWith("PATCH"));
      const refresh = () => act(() => vi.advanceTimersByTimeAsync(31_000));
      return { user, refresh, writes };
    }

    it("keeps a decided item and its note, and the keys decide nothing", async () => {
      const { user, refresh, writes } = await open(page(entry("b", "B")));
      await user.click(screen.getByRole("button", { name: "Reject" }));
      const note = screen.getByLabelText(/What should the client send/);
      await user.type(note, "This is a p");
      await refresh();

      expect(screen.getByText(/no longer waiting/)).toBeInTheDocument();
      expect(await shown("A")).toBeInTheDocument();
      await user.type(note, "ayslip"); // still the same field, not a shortcut
      expect(note).toHaveValue("This is a payslip");
      expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
      await user.click(screen.getByRole("button", { name: "Back" }));
      await user.keyboard("a");
      expect(writes()).toHaveLength(0);

      await user.click(
        screen.getByRole("button", { name: "Show the next item" }),
      );
      expect(await shown("B")).toBeInTheDocument();
      expect(screen.queryByText(/no longer waiting/)).not.toBeInTheDocument();
      await act(() => vi.advanceTimersByTimeAsync(600));
      await user.keyboard("a");
      await waitFor(() => expect(writes()).toHaveLength(1));
    });

    it("goes from a decided item to the one in its place, or to nothing", async () => {
      const { user, refresh } = await open(page(entry("b", "B")));
      await refresh();
      await user.keyboard("j");
      expect(await shown("B")).toBeInTheDocument();
    });

    it("can close the last one", async () => {
      const { user, refresh } = await open(page());
      await refresh();
      await user.click(screen.getByRole("button", { name: "Close this item" }));
      expect(screen.getByText(/Nothing to review/)).toBeInTheDocument();
    });

    it("asks for another look when the client replaced the file", async () => {
      const { user, refresh, writes } = await open(
        page(
          entry("a", "A", check(), { uploads: [upload("newer", check())] }),
          entry("b", "B"),
        ),
      );
      await refresh();
      expect(screen.getByText(/The files changed/)).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Accept" })).toBeDisabled();
      await user.keyboard("a");
      expect(writes()).toHaveLength(0);
      await user.click(screen.getByRole("button", { name: "OK" }));
      expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
      expect(screen.queryByText(/The files changed/)).not.toBeInTheDocument();
    });
  });

  it("ignores the keys while a file is about to be deleted", async () => {
    const calls = stubApi({ ...BASE, [QUEUE]: page(entry("a", "A")) });
    renderWithStore(<ReviewQueue />);
    await shown("A");
    await settle();
    await userEvent.click(
      screen.getByRole("button", { name: "Delete file-a.pdf" }),
    );
    await userEvent.keyboard("a");
    expect(calls.some((call) => call.route.startsWith("PATCH"))).toBe(false);
  });

  it("shows why a decision was refused and loads the queue again", async () => {
    const calls = stubApi({
      ...BASE,
      [QUEUE]: page(entry("a", "A")),
      [patch("a")]: problem(409, "upload_checking", "Still being checked."),
    });
    renderWithStore(<ReviewQueue />);
    await shown("A");
    await settle();
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Still being checked.")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        calls.filter((call) => call.route === QUEUE).length,
      ).toBeGreaterThan(1),
    );
    expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
  });

  it("offers the right decisions for a document the client doesn't have", async () => {
    const declined = entry("a", "Payroll", null, { uploads: [] });
    stubApi({
      ...BASE,
      [QUEUE]: page({
        ...declined,
        item: {
          ...declined.item,
          status: "na_proposed",
          status_note: "No employees.",
        },
      }),
    });
    renderWithStore(<ReviewQueue />);
    expect(await screen.findByText("No employees.")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Mark not needed" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Ask again" })).toBeEnabled(),
    );
    expect(
      screen.queryByRole("button", { name: "Accept" }),
    ).not.toBeInTheDocument();
  });

  it("says so when nothing waits", async () => {
    stubApi({ ...BASE, [QUEUE]: page() });
    renderWithStore(<ReviewQueue />);
    expect(await screen.findByText(/Nothing to review/)).toBeInTheDocument();
  });
});
