import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LoginForm } from "@/components/auth/LoginForm";
import { MfaFlow } from "@/components/auth/MfaFlow";
import { ResetPasswordForm } from "@/components/auth/ResetPasswordForm";
import { AcceptInviteForm } from "@/components/auth/AcceptInviteForm";
import { RecoveryCodes } from "@/components/auth/RecoveryCodes";
import { SignupForm } from "@/components/auth/SignupForm";
import { VerifyEmailForm } from "@/components/auth/VerifyEmailForm";
import { StaffGate } from "@/components/staff/StaffGate";
import LoginPage from "@/app/(auth)/login/page";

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

const TOKEN = "a".repeat(43);
const ME = {
  user: { id: "u", email: "sarah@example.com", full_name: "Sarah Smith" },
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
};

beforeEach(() => {
  clearCookies();
  router.replace.mockReset();
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function signIn() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), "sarah@example.com");
  await user.type(
    screen.getByLabelText("Password"),
    "correct horse battery staple",
  );
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginForm", () => {
  it("fetches a CSRF cookie first, then goes to the right MFA step", async () => {
    const calls = stubApi({
      "GET /api/v1/auth/csrf": { status: 204 },
      "POST /api/v1/auth/login": { status: 200, body: { mfa_enrolled: false } },
    });
    renderWithStore(<LoginForm next="/settings" />);

    await signIn();

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith(
        "/mfa?step=enroll&next=%2Fsettings",
      ),
    );
    expect(calls.map((call) => call.route)).toEqual([
      "GET /api/v1/auth/csrf",
      "POST /api/v1/auth/login",
    ]);
    expect(calls[1]?.body).toEqual({
      email: "sarah@example.com",
      password: "correct horse battery staple",
    });
  });

  it("says the same thing for every refusal", async () => {
    document.cookie = "cf_csrf=present; path=/";
    const calls = stubApi({
      "POST /api/v1/auth/login": problem(401, "unauthenticated"),
    });
    renderWithStore(<LoginForm next="/dashboard" />);

    await signIn();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Those details didn't work",
    );
    expect(calls).toHaveLength(1); // the cookie was there: no CSRF fetch
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("checks the fields before calling the API", async () => {
    const calls = stubApi({});
    renderWithStore(<LoginForm next="/dashboard" />);

    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Sign in" }));

    expect(
      await screen.findByText("Enter your email address."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(calls).toEqual([]);
  });
});

describe("MfaFlow", () => {
  beforeEach(() => {
    document.cookie = "cf_csrf=present; path=/";
  });

  it.each([
    [problem(503, "unavailable"), false],
    [problem(401, "unauthenticated"), true],
    [{ status: 204 }, true],
  ])("signs out (logout answers %j: leaves = %s)", async (response, leaves) => {
    stubApi({ "POST /api/v1/auth/logout": response });
    const user = userEvent.setup();
    renderWithStore(<MfaFlow step="verify" next="/dashboard" />);

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    if (leaves) {
      await waitFor(() =>
        expect(router.replace).toHaveBeenCalledWith("/login?notice=signed_out"),
      );
    } else {
      expect(
        await screen.findByText(/could not sign you out/),
      ).toBeInTheDocument();
      expect(router.replace).not.toHaveBeenCalled();
    }
  });

  it("enrols, shows the recovery codes once, then continues", async () => {
    const codes = Array.from({ length: 10 }, (_, index) => `code-${index}`);
    stubApi({
      "POST /api/v1/auth/mfa/enroll": {
        status: 200,
        body: {
          otpauth_uri: "otpauth://totp/x?secret=ABCDEFGH",
          qr_svg: "data:image/svg+xml;base64,PHN2Zy8+",
        },
      },
      "POST /api/v1/auth/mfa/verify": {
        status: 200,
        body: { recovery_codes: codes },
      },
    });
    const user = userEvent.setup();
    renderWithStore(<MfaFlow step="enroll" next="/settings" />);

    await user.click(screen.getByRole("button", { name: "Show my QR code" }));
    expect(await screen.findByAltText(/QR code/)).toBeInTheDocument();
    expect(screen.getByText("ABCD EFGH")).toBeInTheDocument();
    await user.type(screen.getByLabelText("6-digit code"), "123456");
    await user.click(
      screen.getByRole("button", { name: "Turn on two-factor sign-in" }),
    );

    const list = await screen.findByRole("list", { name: "Recovery codes" });
    expect(list.querySelectorAll("li")).toHaveLength(10);
    const proceed = screen.getByRole("button", { name: "Continue" });
    expect(proceed).toBeDisabled();
    await user.click(screen.getByLabelText(/saved these codes/));
    await user.click(proceed);
    expect(router.replace).toHaveBeenCalledWith("/settings");
  });

  it("switches to enrolment when the account has none yet", async () => {
    stubApi({
      "POST /api/v1/auth/mfa/verify": problem(
        409,
        "conflict",
        "Set up two-factor authentication first.",
      ),
    });
    const user = userEvent.setup();
    renderWithStore(<MfaFlow step="verify" next="/dashboard" />);

    await user.type(screen.getByLabelText("6-digit code"), "123456");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByText("Set up two-factor authentication first."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Show my QR code" }),
    ).toBeInTheDocument();
  });

  it("shows a wrong code on the field and clears it", async () => {
    stubApi({
      "POST /api/v1/auth/mfa/verify": problem(
        422,
        "validation_failed",
        "Check the code.",
        [
          {
            field: "code",
            code: "incorrect",
            message: "That code is not right.",
          },
        ],
      ),
    });
    const user = userEvent.setup();
    renderWithStore(<MfaFlow step="verify" next="/dashboard" />);

    await user.type(screen.getByLabelText("6-digit code"), "000000");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByText("That code is not right."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("6-digit code")).toHaveValue("");
  });

  it("sends an expired pre-MFA session back to sign in", async () => {
    stubApi({
      "POST /api/v1/auth/mfa/recover": problem(401, "unauthenticated"),
    });
    const user = userEvent.setup();
    renderWithStore(<MfaFlow step="verify" next="/settings" />);

    await user.click(
      screen.getByRole("button", { name: "Use a recovery code" }),
    );
    await user.type(screen.getByLabelText("Recovery code"), "abcd-efgh");
    await user.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() =>
      expect(router.replace).toHaveBeenCalledWith(
        "/login?notice=expired&next=%2Fsettings",
      ),
    );
  });
});

describe("StaffGate", () => {
  it("shows the page once /auth/me answers", async () => {
    stubApi({ "GET /api/v1/auth/me": { status: 200, body: ME } });
    renderWithStore(<StaffGate>secret page</StaffGate>);

    expect(await screen.findByText("secret page")).toBeInTheDocument();
  });

  it.each([
    [
      problem(401, "mfa_required"),
      "/mfa?step=verify&next=%2Fsettings%3Ftab%3Dmembers",
    ],
    [
      problem(401, "unauthenticated"),
      "/login?notice=expired&next=%2Fsettings%3Ftab%3Dmembers",
    ],
  ])(
    "redirects %j with a full page load (dropping cached data), without showing the page",
    async (response, target) => {
      window.history.replaceState(null, "", "/settings?tab=members");
      const replace = vi.fn();
      vi.stubGlobal("location", { ...window.location, replace });
      stubApi({ "GET /api/v1/auth/me": response });
      renderWithStore(<StaffGate>secret page</StaffGate>);

      await waitFor(() => expect(replace).toHaveBeenCalledWith(target));
      expect(router.replace).not.toHaveBeenCalled();
      expect(screen.queryByText("secret page")).not.toBeInTheDocument();
    },
  );

  it("offers a retry when the API is down", async () => {
    stubApi({
      "GET /api/v1/auth/me": [
        problem(503, "unavailable"),
        { status: 200, body: ME },
      ],
    });
    renderWithStore(<StaffGate>secret page</StaffGate>);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "having trouble",
    );
    await userEvent
      .setup()
      .click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("secret page")).toBeInTheDocument();
  });
});

describe("ResetPasswordForm", () => {
  it("takes the token out of the address bar on open", () => {
    window.history.replaceState(null, "", `/reset?token=${TOKEN}`);
    stubApi({});
    renderWithStore(<ResetPasswordForm token={TOKEN} />);

    expect(window.location.pathname + window.location.search).toBe("/reset");
  });

  it("offers a new link when the token is no longer valid", async () => {
    document.cookie = "cf_csrf=present; path=/";
    const calls = stubApi({
      "POST /api/v1/auth/password/reset": problem(
        422,
        "validation_failed",
        "Invalid.",
        [
          {
            field: "token",
            code: "invalid_or_expired",
            message: "This link is invalid or has expired.",
          },
        ],
      ),
    });
    const user = userEvent.setup();
    renderWithStore(<ResetPasswordForm token={TOKEN} />);

    await user.type(
      screen.getByLabelText("New password"),
      "correct horse battery staple",
    );
    await user.type(
      screen.getByLabelText("Confirm new password"),
      "correct horse battery staple",
    );
    await user.click(screen.getByRole("button", { name: "Change password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "invalid, used or expired",
    );
    expect(
      screen.getByRole("button", { name: "Send reset link" }),
    ).toBeInTheDocument();
    expect(calls[0]?.body).toEqual({
      token: TOKEN,
      new_password: "correct horse battery staple",
    });
  });
});

const PASSWORD = "correct horse battery staple";

describe("SignupForm", () => {
  beforeEach(() => {
    document.cookie = "cf_csrf=present; path=/";
  });

  async function fill() {
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Practice name"), "Smith & Co");
    await user.type(screen.getByLabelText("Your name"), "Sarah Smith");
    await user.type(screen.getByLabelText("Email"), "sarah@example.com");
    await user.type(screen.getByLabelText("Password"), PASSWORD);
    await user.selectOptions(screen.getByLabelText("Country"), "GB");
    await user.click(screen.getByRole("button", { name: "Create account" }));
  }

  it("says the same thing for any address and moves focus to the result", async () => {
    const calls = stubApi({ "POST /api/v1/auth/signup": { status: 202 } });
    renderWithStore(<SignupForm />);

    await fill();

    const heading = await screen.findByRole("heading", {
      name: "Check your email",
    });
    expect(heading).toHaveFocus();
    expect(calls[0]?.body).toMatchObject({
      email: "sarah@example.com",
      country: "GB",
    });
    expect(typeof (calls[0]?.body as { timezone: unknown }).timezone).toBe(
      "string",
    );
  });

  it("puts the API's password errors on the password field", async () => {
    stubApi({
      "POST /api/v1/auth/signup": problem(
        422,
        "validation_failed",
        "Check the fields.",
        [
          {
            field: "password",
            code: "too_common",
            message: "This password is too common.",
          },
        ],
      ),
    });
    renderWithStore(<SignupForm />);

    await fill();

    expect(
      await screen.findByText("This password is too common."),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("VerifyEmailForm", () => {
  beforeEach(() => {
    document.cookie = "cf_csrf=present; path=/";
  });

  it("sends nothing until the button is pressed and drops the token from the URL", () => {
    window.history.replaceState(null, "", `/verify-email?token=${TOKEN}`);
    const calls = stubApi({});
    renderWithStore(<VerifyEmailForm token={TOKEN} />);

    expect(calls).toEqual([]);
    expect(window.location.search).toBe("");
  });

  it("keeps the form after a wrong password, and shows the expired view for a bad link", async () => {
    stubApi({
      "POST /api/v1/auth/verify-email": [
        problem(422, "validation_failed", "Check the fields.", [
          {
            field: "password",
            code: "incorrect",
            message: "That password is not right.",
          },
        ]),
        problem(422, "validation_failed", "Invalid.", [
          { field: "token", code: "invalid_or_expired", message: "Expired." },
        ]),
      ],
    });
    const user = userEvent.setup();
    renderWithStore(<VerifyEmailForm token={TOKEN} />);

    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Verify email" }));
    expect(
      await screen.findByText("That password is not right."),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Verify email" }));
    expect(
      await screen.findByRole("heading", { name: "This link has expired" }),
    ).toHaveFocus();
  });
});

describe("AcceptInviteForm", () => {
  beforeEach(() => {
    document.cookie = "cf_csrf=present; path=/";
  });

  async function accept() {
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Your name"), "Tom Jones");
    await user.type(screen.getByLabelText("Password"), PASSWORD);
    await user.type(screen.getByLabelText("Confirm password"), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));
  }

  it.each([
    [problem(402, "plan_limit_exceeded"), "no free seats"],
    [
      problem(
        409,
        "conflict",
        "This address already has a ClientFlow account.",
      ),
      "already has",
    ],
  ])("explains %j and keeps the form", async (response, text) => {
    stubApi({ "POST /api/v1/auth/invites/accept": response });
    renderWithStore(<AcceptInviteForm token={TOKEN} />);

    await accept();

    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(
      screen.getByRole("button", { name: "Create account" }),
    ).toBeInTheDocument();
  });

  it("refuses mismatched passwords before calling the API", async () => {
    const calls = stubApi({});
    const user = userEvent.setup();
    renderWithStore(<AcceptInviteForm token={TOKEN} />);

    await user.type(screen.getByLabelText("Your name"), "Tom Jones");
    await user.type(screen.getByLabelText("Password"), PASSWORD);
    await user.type(screen.getByLabelText("Confirm password"), `${PASSWORD}!`);
    await user.click(screen.getByRole("button", { name: "Create account" }));

    expect(
      await screen.findByText("The passwords don't match."),
    ).toBeInTheDocument();
    expect(calls).toEqual([]);
  });
});

describe("RecoveryCodes", () => {
  it("asks before leaving the page until the codes are saved", async () => {
    renderWithStore(<RecoveryCodes codes={["aaaa-bbbb"]} onDone={vi.fn()} />);
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };

    expect(leave()).toBe(true);
    await userEvent.setup().click(screen.getByLabelText(/saved these codes/));
    expect(leave()).toBe(false);
  });

  it("says so when the clipboard is blocked", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(
      new Error("blocked"),
    );
    renderWithStore(<RecoveryCodes codes={["aaaa-bbbb"]} onDone={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: "Copy" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Copying didn't work",
    );
  });
});

describe("LoginPage", () => {
  it.each(["__proto__", "constructor", "nope"])(
    "ignores the unknown notice %s",
    async (notice) => {
      stubApi({});
      const page = await LoginPage({
        params: Promise.resolve({}),
        searchParams: Promise.resolve({ notice, next: "/..//evil.example" }),
      } as PageProps<"/login">);
      renderWithStore(page);

      expect(
        screen.getByRole("heading", { name: "Sign in" }),
      ).toBeInTheDocument();
      expect(screen.queryByRole("status")).not.toBeInTheDocument();
    },
  );
});
