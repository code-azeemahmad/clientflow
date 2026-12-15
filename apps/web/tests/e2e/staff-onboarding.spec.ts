/**
 * Staff onboarding against the local stack (`make dev`, migrated; Mailpit on :8025):
 * sign up -> verify from the email -> sign in -> set up two-factor -> invite a colleague ->
 * the colleague accepts and signs in. Needs FIELD_ENCRYPTION_KEY in apps/api/.env
 * (`make dev-key`).
 *
 * Each run signs up a new practice and sends emails: the API's per-IP limits on signup and
 * sign-in (docs/security.md) allow a few dozen runs an hour against one stack.
 */
import { expect, test, type Page } from "@playwright/test";

import { linkFromEmail } from "./support/mailpit";
import { freshTotp } from "./support/totp";

const PASSWORD = "correct horse battery staple";

// Two accounts, several emails and password hashes: about 30 s on a dev stack.
test.setTimeout(90_000);

/** Opens the link from the newest matching email, which must point at the app under test. */
async function openEmailLink(page: Page, to: string, path: RegExp) {
  const link = await linkFromEmail(to, path);
  expect(new URL(link).origin, "APP_BASE_URL must match the E2E base URL").toBe(
    new URL(test.info().project.use.baseURL ?? "").origin,
  );
  await page.goto(link);
}

async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("a new practice signs up, sets up two-factor and invites a colleague", async ({
  page,
  browser,
}) => {
  const run = Date.now().toString(36);
  const owner = `owner-${run}@example.com`;
  const colleague = `colleague-${run}@example.com`;

  // A staff page without a session goes to sign-in, keeping the destination.
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login\?next=%2Fsettings/);

  await page.goto("/signup");
  await page.getByLabel("Practice name").fill(`E2E Practice ${run}`);
  await page.getByLabel("Your name").fill("Olivia Owner");
  await page.getByLabel("Email").fill(owner);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Country").selectOption("GB");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your email" }),
  ).toBeVisible();

  await openEmailLink(page, owner, /^\/verify-email$/);
  await expect(page).toHaveURL(/\/verify-email$/); // the token left the address bar
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Verify email" }).click();
  await expect(
    page.getByRole("heading", { name: "Email verified" }),
  ).toBeVisible();

  await signIn(page, owner);
  await expect(
    page.getByRole("heading", { name: "Set up two-factor sign-in" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Show my QR code" }).click();
  const qr = page.getByAltText(/QR code/);
  await expect(
    qr,
    "MFA enrolment failed: is FIELD_ENCRYPTION_KEY set in apps/api/.env? (make dev-key)",
  ).toBeVisible();
  const key = await page
    .getByText(/Enter this key instead/)
    .locator("span")
    .innerText();
  await page.getByLabel("6-digit code").fill(await freshTotp(key));
  await page
    .getByRole("button", { name: "Turn on two-factor sign-in" })
    .click();

  const codes = page
    .getByRole("list", { name: "Recovery codes" })
    .getByRole("listitem");
  await expect(codes).toHaveCount(10);
  await page.getByLabel(/saved these codes/).check();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();

  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Settings" })
    .click();
  await page.getByRole("tab", { name: "Members" }).click();
  await page.getByLabel("Email").fill(colleague);
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByText(`Invitation sent to ${colleague}`)).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Pending invitations" }),
  ).toContainText(colleague);

  // The colleague, in a browser of their own.
  const context = await browser.newContext();
  try {
    const theirs = await context.newPage();
    await openEmailLink(theirs, colleague, /^\/invite\/[A-Za-z0-9_-]{43}$/);
    await expect(theirs).toHaveURL(/\/invite$/);
    await theirs.getByLabel("Your name").fill("Carl Colleague");
    await theirs.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await theirs.getByLabel("Confirm password").fill(PASSWORD);
    await theirs.getByRole("button", { name: "Create account" }).click();
    await expect(
      theirs.getByRole("heading", { name: "You're in" }),
    ).toBeVisible();
    await signIn(theirs, colleague);
    await expect(
      theirs.getByRole("heading", { name: "Set up two-factor sign-in" }),
    ).toBeVisible();
  } finally {
    await context.close();
  }

  // The owner sees them as a member, and the invitation is no longer pending.
  await page.reload();
  await expect(
    page.getByRole("cell", { name: "Carl Colleague", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("No pending invitations.")).toBeVisible();

  // Signing out ends the session: staff pages go back to sign-in.
  await page.getByRole("button", { name: /Olivia Owner/ }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login\?notice=signed_out/);
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login/);
});
