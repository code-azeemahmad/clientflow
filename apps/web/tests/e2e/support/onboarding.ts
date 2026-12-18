/** Creating and signing in staff accounts, shared by the E2E journeys. */
import { expect, test, type Page } from "@playwright/test";

import { linkFromEmail } from "./mailpit";
import { freshTotp } from "./totp";

export const PASSWORD = "correct horse battery staple";

/** Opens the link from the newest matching email, which must point at the app under test. */
export async function openEmailLink(page: Page, to: string, path: RegExp) {
  const link = await linkFromEmail(to, path);
  expect(new URL(link).origin, "APP_BASE_URL must match the E2E base URL").toBe(
    new URL(test.info().project.use.baseURL ?? "").origin,
  );
  await page.goto(link);
}

export async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Sign up -> verify from the email -> sign in -> set up two-factor, ending on the dashboard. */
export async function signUpOwner(
  page: Page,
  { email, firm, name }: { email: string; firm: string; name: string },
) {
  await page.goto("/signup");
  await page.getByLabel("Practice name").fill(firm);
  await page.getByLabel("Your name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Country").selectOption("GB");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(
    page.getByRole("heading", { name: "Check your email" }),
  ).toBeVisible();

  await openEmailLink(page, email, /^\/verify-email$/);
  await expect(page).toHaveURL(/\/verify-email$/); // the token left the address bar
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Verify email" }).click();
  await expect(
    page.getByRole("heading", { name: "Email verified" }),
  ).toBeVisible();

  await signIn(page, email);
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
}
