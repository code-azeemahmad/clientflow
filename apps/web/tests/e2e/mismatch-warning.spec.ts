/**
 * A file that looks wrong, against the local stack (`make dev`; the fake AI adapter answers by file
 * name): the client is warned and replaces it, staff see the result in the review queue, ask for
 * a new check and decide from the keyboard.
 */
import { expect, test } from "@playwright/test";

import { PDF } from "./support/files";
import { addClient, createRequest, openPortal } from "./support/journey";
import { linkFromEmail } from "./support/mailpit";
import { signUpOwner } from "./support/onboarding";

test.setTimeout(150_000);

test("a client is warned about a wrong document and staff review the result", async ({
  page,
  browser,
}) => {
  const run = Date.now().toString(36);
  const email = `mismatch-client-${run}@example.com`;
  await signUpOwner(page, {
    email: `mismatch-owner-${run}@example.com`,
    firm: `Mismatch Practice ${run}`,
    name: "Olivia Owner",
  });
  await addClient(page, `Acme ${run}`, email);
  const requestId = await createRequest(page, [
    { title: "March statement", expected_doc_type: "bank_statement" },
    { title: "April statement", expected_doc_type: "bank_statement" },
  ]);
  await page.goto(`/requests/${requestId}`);
  await page.getByRole("button", { name: "Send to client" }).click();
  const link = await linkFromEmail(email, /^\/p\/[A-Za-z0-9_-]{43}$/);

  const { context, client } = await openPortal(browser, link);
  try {
    const wrong = (name: string) => ({
      name,
      mimeType: "application/pdf",
      buffer: PDF,
    });
    const march = client.getByRole("list", {
      name: "Files for March statement",
    });
    await client
      .getByLabel("Choose a file for March statement")
      .setInputFiles(wrong("march-wrongtype.pdf"));
    // docs/testing.md §5: within 10 s of the scan with the fake adapter.
    await expect(march.getByText(/This looks like “Payslip”/)).toBeVisible({
      timeout: 30_000,
    });
    await expect(march.getByText("Check this")).toBeVisible();
    await march.getByLabel(/^Replace file/).setInputFiles(wrong("march.pdf"));
    await expect(march.getByText("Looks good")).toBeVisible({
      timeout: 30_000,
    });
    await expect(march.getByText("march-wrongtype.pdf")).toHaveCount(0);

    // The second wrong file is left as it is: the practice decides.
    await client
      .getByLabel("Choose a file for April statement")
      .setInputFiles(wrong("april-wrongtype.pdf"));
    const april = client.getByRole("list", {
      name: "Files for April statement",
    });
    await expect(april.getByText(/This looks like “Payslip”/)).toBeVisible({
      timeout: 30_000,
    });
  } finally {
    await context.close();
  }

  // Staff: the problem comes first, although it arrived last.
  await page.getByRole("link", { name: "Review", exact: true }).click();
  await expect(page).toHaveURL(/\/review$/);
  const opened = (title: string) =>
    page.getByRole("heading", { name: title, level: 2 });
  await expect(opened("April statement")).toBeVisible();
  const detail = page.getByRole("region", { name: "Selected item" });
  await expect(
    detail.getByText("Looks like “Payslip”, not “Bank statement”."),
  ).toBeVisible();

  await detail
    .getByRole("button", { name: "Check april-wrongtype.pdf again" })
    .click();
  await expect(detail.getByText("Checking…")).toBeVisible();
  await expect(detail.getByText("Check this")).toBeVisible({ timeout: 30_000 });

  await page.keyboard.press("r");
  await page
    .getByLabel("What should the client send instead?")
    .fill("This is a payslip. Please send the bank statement.");
  await detail.getByRole("button", { name: "Reject" }).click();
  await expect(opened("March statement")).toBeVisible();
  await expect(detail.getByText("Verified")).toBeVisible();
  // Keys wait half a second after an item opens, so a double press cannot decide the next one.
  await expect(async () => {
    await page.keyboard.press("a");
    await expect(page.getByText(/Nothing to review/)).toBeVisible({
      timeout: 2_000,
    });
  }).toPass();
});
