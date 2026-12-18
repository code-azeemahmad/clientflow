/**
 * Staff onboarding against the local stack (`make dev`, migrated; Mailpit on :8025):
 * sign up -> verify from the email -> sign in -> set up two-factor -> invite a colleague ->
 * the colleague accepts and signs in. Needs FIELD_ENCRYPTION_KEY in apps/api/.env
 * (`make dev-key`).
 *
 * Each run signs up a new practice and sends emails: the API's per-IP limits on signup and
 * sign-in (docs/security.md) allow a few dozen runs an hour against one stack.
 */
import { expect, test } from "@playwright/test";

import {
  openEmailLink,
  PASSWORD,
  signIn,
  signUpOwner,
} from "./support/onboarding";

// Two accounts, several emails and password hashes: about 30 s on a dev stack.
test.setTimeout(90_000);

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

  await signUpOwner(page, {
    email: owner,
    firm: `E2E Practice ${run}`,
    name: "Olivia Owner",
  });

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
