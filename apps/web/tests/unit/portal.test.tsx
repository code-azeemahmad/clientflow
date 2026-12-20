import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpenRequest } from "@/components/portal/OpenRequest";
import { PortalRequest } from "@/components/portal/PortalRequest";
import type { PortalItem, PortalUpload, PortalView } from "@/lib/api/generated";
import { groupItems, takesFile, uploadChanges } from "@/lib/portal/view";
import { PutFailedError, putFile } from "@/lib/upload";

import {
  clearCookies,
  problem,
  renderWithStore,
  router,
  stubApi,
} from "./support";

vi.mock(
  "next/navigation",
  async () => (await import("./support")).nextNavigationMock,
);
vi.mock("@/lib/upload", async (original) => ({
  ...(await original<typeof import("@/lib/upload")>()),
  putFile: vi.fn(),
}));
const put = vi.mocked(putFile);

const TOKEN = "a".repeat(43);
const UPLOAD_ID = "77777777-7777-4777-8777-777777777777";
const CSRF = { status: 204 };
const VIEW_ROUTE = "GET /api/v1/portal/request";

function item(overrides: Partial<PortalItem> = {}): PortalItem {
  return {
    id: "item-1",
    title: "Bank statement",
    help_text: null,
    required: true,
    allow_multiple: false,
    status: "missing",
    status_note: null,
    uploads: [],
    ...overrides,
  };
}

function file(
  state: PortalUpload["state"],
  overrides: Partial<PortalUpload> = {},
): PortalUpload {
  return {
    id: UPLOAD_ID,
    filename: "march.pdf",
    state,
    removable: true,
    ...overrides,
  };
}

function view(
  items: PortalItem[],
  overrides: Partial<PortalView> = {},
): PortalView {
  return {
    firm: { name: "Smith & Co", is_demo: false },
    request: {
      title: "Q1 records",
      due_date: "2027-01-14",
      status: "in_progress",
    },
    items,
    is_preview: false,
    ...overrides,
  };
}

const ok = (body: unknown) => ({ status: 200, body });
const PDF = new File(["%PDF-1.7"], "march.pdf", { type: "application/pdf" });
const CREATED = {
  status: 201,
  body: {
    upload_id: UPLOAD_ID,
    url: "https://storage.example/signed",
    headers: { "Content-Type": "application/pdf" },
    expires_at: "2026-12-18T10:05:00Z",
  },
};

beforeEach(() => {
  router.replace.mockReset();
  put.mockReset();
  put.mockResolvedValue(undefined);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  clearCookies();
});

describe("the link page", () => {
  it("starts a session only when the button is pressed", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      "POST /api/v1/portal/session": ok({
        firm_name: "Smith & Co",
        request_title: "Q1 records",
      }),
    });
    const { store } = renderWithStore(<OpenRequest token={TOKEN} />);
    expect(calls).toEqual([]);

    await userEvent.click(
      screen.getByRole("button", { name: "Open my request" }),
    );

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/p/request"),
    );
    expect(calls.at(-1)).toEqual({
      route: "POST /api/v1/portal/session",
      body: { token: TOKEN },
      csrf: "test-token",
    });
    await waitFor(() =>
      expect(JSON.stringify(store.getState())).not.toContain(TOKEN),
    );
  });

  it("says the link no longer works, whatever the reason", async () => {
    stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      "POST /api/v1/portal/session": problem(404, "not_found"),
    });
    renderWithStore(<OpenRequest token={TOKEN} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Open my request" }),
    );
    expect(
      await screen.findByRole("heading", { name: /doesn't work any more/ }),
    ).toHaveFocus();
    expect(router.replace).not.toHaveBeenCalled();
  });
});

describe("what the portal derives from the API", () => {
  it("puts outstanding items first and done ones last", () => {
    const statuses: PortalItem["status"][] = [
      "accepted",
      "received",
      "missing",
      "not_applicable",
      "na_proposed",
      "rejected",
    ];
    const groups = groupItems(
      statuses.map((status) => item({ id: status, status })),
    );
    expect(groups.toSend.map((i) => i.id)).toEqual(["missing", "rejected"]);
    expect(groups.sent.map((i) => i.id)).toEqual(["received", "na_proposed"]);
    expect(groups.done.map((i) => i.id)).toEqual([
      "accepted",
      "not_applicable",
    ]);
  });

  it.each([
    ["an empty item", item(), true],
    ["one file already", item({ uploads: [file("looks_good")] }), false],
    ["only a refused file", item({ uploads: [file("file_rejected")] }), true],
    [
      "several allowed",
      item({ allow_multiple: true, uploads: [file("looks_good")] }),
      true,
    ],
    [
      "a replacement asked for",
      item({ status: "rejected", uploads: [file("rejected_by_staff")] }),
      true,
    ],
    [
      "an accepted item",
      item({ status: "accepted", allow_multiple: true }),
      false,
    ],
  ])("offers an upload for %s: %s", (_case, subject, expected) => {
    expect(takesFile(subject)).toBe(expected);
  });

  it("announces only files whose state changed", () => {
    const before = view([
      item({
        uploads: [
          file("checking"),
          file("looks_good", { id: "b", filename: "b.pdf" }),
        ],
      }),
    ]);
    const after = view([
      item({
        uploads: [
          file("looks_good"),
          file("looks_good", { id: "b", filename: "b.pdf" }),
        ],
      }),
    ]);
    expect(uploadChanges(before, after)).toBe("march.pdf: Looks good");
    expect(uploadChanges(after, after)).toBe("");
  });
});

describe("the request page", () => {
  it("uploads a file, then polls until the check is over", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let finishPut: () => void = () => undefined;
    put.mockImplementation(({ onProgress }) => {
      onProgress(40);
      return new Promise((resolve) => (finishPut = resolve));
    });
    const calls = stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: [
        ok(view([item()])),
        ok(view([item({ uploads: [file("uploading")] })])),
        ok(view([item({ uploads: [file("checking")] })])),
        ok(view([item({ status: "received", uploads: [file("looks_good")] })])),
      ],
      "POST /api/v1/portal/uploads": CREATED,
      [`POST /api/v1/portal/uploads/${UPLOAD_ID}/complete`]: {
        status: 202,
        body: { state: "checking" },
      },
    });
    renderWithStore(<PortalRequest />);

    fireEvent.change(
      await screen.findByLabelText("Choose a file for Bank statement"),
      { target: { files: [PDF] } },
    );

    expect(
      await screen.findByRole("progressbar", { name: "Sending march.pdf" }),
    ).toHaveAttribute("value", "40");
    expect(
      calls.find((call) => call.route === "POST /api/v1/portal/uploads"),
    ).toMatchObject({
      body: {
        item_id: "item-1",
        filename: "march.pdf",
        content_type: "application/pdf",
        size_bytes: PDF.size,
      },
      csrf: "test-token",
    });

    await act(async () => {
      finishPut();
      await Promise.resolve();
    });
    expect(await screen.findByText("Checking…")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(await screen.findByText("Looks good")).toBeInTheDocument();
    expect(screen.getByText("march.pdf: Looks good")).toBeInTheDocument();
    expect(screen.getByText("That's everything for now.")).toBeInTheDocument();

    // Nothing left to check: polling stops.
    const before = calls.length;
    await act(() => vi.advanceTimersByTimeAsync(15_000));
    expect(calls).toHaveLength(before);
  });

  it("frees the item when the transfer fails, so it can be tried again", async () => {
    put.mockRejectedValue(new PutFailedError("no"));
    const calls = stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: ok(view([item()])),
      "POST /api/v1/portal/uploads": CREATED,
      [`DELETE /api/v1/portal/uploads/${UPLOAD_ID}`]: { status: 204 },
    });
    renderWithStore(<PortalRequest />);
    fireEvent.change(
      await screen.findByLabelText("Choose a file for Bank statement"),
      { target: { files: [PDF] } },
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(/interrupted/);
    expect(
      calls.some((call) => call.route.startsWith("DELETE /api/v1/portal")),
    ).toBe(true);
    expect(
      screen.getByLabelText("Choose a file for Bank statement"),
    ).toBeInTheDocument();
  });

  it("asks for a lost /complete answer again before giving up", async () => {
    const complete = `POST /api/v1/portal/uploads/${UPLOAD_ID}/complete`;
    const calls = stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: ok(view([item()])),
      "POST /api/v1/portal/uploads": CREATED,
      [complete]: [
        problem(503, "upstream_unavailable"),
        problem(409, "upload_not_pending"), // the first one had gone through
      ],
    });
    renderWithStore(<PortalRequest />);
    fireEvent.change(
      await screen.findByLabelText("Choose a file for Bank statement"),
      { target: { files: [PDF] } },
    );
    await waitFor(() =>
      expect(calls.filter((call) => call.route === complete)).toHaveLength(2),
    );
    await screen.findByLabelText("Choose a file for Bank statement");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(calls.some((call) => call.route.startsWith("DELETE"))).toBe(false);
  });

  describe("replacing a file that looks wrong", () => {
    const NEW_ID = "88888888-8888-4888-8888-888888888888";
    const WARNING = "This looks like “Payslip”, but we asked for “Other”.";
    const wrong = file("warning", { warning: WARNING });
    const REMOVE = `DELETE /api/v1/portal/uploads/${UPLOAD_ID}`;
    const CREATE = "POST /api/v1/portal/uploads";
    const COMPLETE = `POST /api/v1/portal/uploads/${NEW_ID}/complete`;

    async function replaceIn(
      takesSeveral: boolean,
      routes: Parameters<typeof stubApi>[0] = {},
    ) {
      const calls = stubApi({
        "GET /api/v1/auth/csrf": CSRF,
        [VIEW_ROUTE]: ok(
          view([
            item({
              status: "received",
              allow_multiple: takesSeveral,
              uploads: [wrong],
            }),
          ]),
        ),
        [REMOVE]: { status: 204 },
        [CREATE]: {
          status: 201,
          body: { ...CREATED.body, upload_id: NEW_ID },
        },
        [COMPLETE]: { status: 202, body: { state: "checking" } },
        ...routes,
      });
      renderWithStore(<PortalRequest />);
      expect(await screen.findByText(WARNING)).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText(/^Replace file/), {
        target: { files: [PDF] },
      });
      return calls;
    }
    const writes = (calls: { route: string }[]) =>
      calls.map((call) => call.route).filter((r) => !r.startsWith("GET"));

    it("makes room first when the item takes one file", async () => {
      const calls = await replaceIn(false);
      await waitFor(() =>
        expect(writes(calls)).toEqual([REMOVE, CREATE, COMPLETE]),
      );
    });

    it("keeps the old file until the new one is in when there is room", async () => {
      const calls = await replaceIn(true);
      await waitFor(() =>
        expect(writes(calls)).toEqual([CREATE, COMPLETE, REMOVE]),
      );
    });

    it("never takes back the new file when the old one can't be removed", async () => {
      const calls = await replaceIn(true, {
        [REMOVE]: problem(409, "item_closed", "It is already accepted."),
      });
      expect(await screen.findByRole("alert")).toHaveTextContent(
        /new file was sent, but the earlier one/,
      );
      expect(writes(calls)).toEqual([CREATE, COMPLETE, REMOVE]);
    });

    it("keeps the old file when the new one turns out not to be usable", async () => {
      const calls = await replaceIn(true, {
        [COMPLETE]: { status: 202, body: { state: "file_rejected" } },
      });
      await waitFor(() => expect(writes(calls)).toEqual([CREATE, COMPLETE]));
      await screen.findByLabelText(/^Replace file/); // finished
      expect(writes(calls)).toEqual([CREATE, COMPLETE]);
    });

    it("says the old file is gone when the new one could not be sent", async () => {
      await replaceIn(false, {
        [CREATE]: problem(409, "storage_full", "No space left."),
      });
      expect(await screen.findByRole("alert")).toHaveTextContent(
        /No space left\. Your earlier file was removed/,
      );
    });

    it("is not offered for a file from an earlier link, or in a preview", async () => {
      stubApi({
        [VIEW_ROUTE]: ok(
          view([
            item({
              status: "received",
              uploads: [{ ...wrong, removable: false }],
            }),
          ]),
        ),
      });
      renderWithStore(<PortalRequest />);
      expect(await screen.findByText(WARNING)).toBeInTheDocument();
      expect(screen.queryByLabelText(/^Replace file/)).not.toBeInTheDocument();
    });
  });

  it("refuses a wrong file before calling the API", async () => {
    const calls = stubApi({ [VIEW_ROUTE]: ok(view([item()])) });
    renderWithStore(<PortalRequest />);
    fireEvent.change(
      await screen.findByLabelText("Choose a file for Bank statement"),
      {
        target: {
          files: [new File(["hi"], "notes.txt", { type: "text/plain" })],
        },
      },
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please choose a PDF, JPG or PNG file.",
    );
    expect(calls.map((call) => call.route)).toEqual([VIEW_ROUTE]);
  });

  it("needs a note for I don't have this, and sends it", async () => {
    const route = "POST /api/v1/portal/items/item-1/not-applicable";
    const after = view([
      item({ status: "na_proposed", status_note: "No employees." }),
    ]);
    const calls = stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: [ok(view([item()])), ok(after)],
      [route]: ok(after),
    });
    renderWithStore(<PortalRequest />);
    await userEvent.click(
      await screen.findByRole("button", { name: /^I don't have this/ }),
    );
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("textbox")).toHaveFocus();
    await userEvent.click(
      dialog.getByRole("button", { name: "Tell my accountant" }),
    );
    expect(dialog.getByRole("textbox")).toHaveAttribute("aria-invalid", "true");
    expect(calls.some((call) => call.route === route)).toBe(false);

    await userEvent.type(dialog.getByRole("textbox"), "No employees.");
    await userEvent.click(
      dialog.getByRole("button", { name: "Tell my accountant" }),
    );
    expect(await screen.findByText("You don't have it")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Bank statement" }),
    ).toHaveFocus();
    expect(calls.find((call) => call.route === route)?.body).toEqual({
      note: "No employees.",
    });
  });

  it("offers Remove only for files sent from this link", async () => {
    stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: ok(
        view([
          item({
            status: "received",
            allow_multiple: true,
            uploads: [
              file("looks_good"),
              file("looks_good", {
                id: "older",
                filename: "april.pdf",
                removable: false,
              }),
            ],
          }),
        ]),
      ),
    });
    renderWithStore(<PortalRequest />);

    expect(
      await screen.findByRole("button", { name: "Remove march.pdf" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Remove april.pdf" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getAllByText(/ask your accountant to remove it/),
    ).toHaveLength(1);
  });

  it("is read-only in a preview and goes back to the request", async () => {
    stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: ok(
        view([item({ uploads: [file("looks_good")] })], { is_preview: true }),
      ),
      "POST /api/v1/portal/logout": { status: 204 },
    });
    renderWithStore(<PortalRequest staffPath="/requests/r1" />);
    await screen.findByText(/This is what your client sees/);
    expect(screen.queryByLabelText(/Choose a file/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Remove|don't have this/ }),
    ).not.toBeInTheDocument();

    await userEvent.click(
      screen.getByRole("button", { name: "Close preview" }),
    );
    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith("/requests/r1"),
    );
  });

  it("asks for the link again once the session is over", async () => {
    stubApi({ [VIEW_ROUTE]: problem(401, "not_authenticated") });
    renderWithStore(<PortalRequest />);
    expect(
      await screen.findByRole("heading", {
        name: "Please open your link again",
      }),
    ).toBeInTheDocument();
  });

  it("shows the reviewer's note, the made-up-documents notice and the finished state", async () => {
    stubApi({
      [VIEW_ROUTE]: ok(
        view(
          [
            item({ status: "rejected", status_note: "Page 2 is missing." }),
            item({ id: "item-2", title: "Payroll", status: "accepted" }),
          ],
          // Not a demo: every practice's files go to the AI provider.
          { firm: { name: "Smith & Co", is_demo: false } },
        ),
      ),
    });
    renderWithStore(<PortalRequest />);
    expect(await screen.findByText("Page 2 is missing.")).toBeInTheDocument();
    expect(screen.getByText(/made-up documents only/)).toBeInTheDocument();
    expect(screen.getByText("Done (1)")).toBeInTheDocument();
  });

  it("keeps sending a file when its item changes group", async () => {
    let signal: AbortSignal | undefined;
    put.mockImplementation((options) => {
      signal = options.signal;
      return new Promise(() => undefined);
    });
    const first = file("checking", { id: "first", filename: "first.pdf" });
    const many = { allow_multiple: true };
    stubApi({
      "GET /api/v1/auth/csrf": CSRF,
      [VIEW_ROUTE]: [
        ok(view([item({ ...many, uploads: [first] })])),
        // The first file passed while the second is on its way: "Still needed" -> "Sent".
        ok(
          view([
            item({
              ...many,
              status: "received",
              uploads: [{ ...first, state: "looks_good" }],
            }),
          ]),
        ),
      ],
      "POST /api/v1/portal/uploads": CREATED,
    });
    renderWithStore(<PortalRequest />);
    fireEvent.change(
      await screen.findByLabelText("Add another file for Bank statement"),
      { target: { files: [PDF] } },
    );
    expect(
      await screen.findByRole("heading", { name: "Sent" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("progressbar", { name: "Sending march.pdf" }),
    ).toBeInTheDocument();
    expect(signal?.aborted).toBe(false);
  });
});
