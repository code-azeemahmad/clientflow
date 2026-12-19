/**
 * A rejected document, against the local stack: staff reject with a note -> the client is emailed
 * the note -> they upload a new file from that link -> it is accepted. Slow on purpose:
 * rejections are collected for 5 minutes before the email goes out (D-43).
 */
import { expect, test } from "@playwright/test";

import { addClient, openPortal, uploadPdf } from "./support/journey";
import { linkFromEmail, PORTAL_LINK } from "./support/mailpit";
import { signUpOwner } from "./support/onboarding";

const COLLECTED_AND_SENT = 8 * 60_000;
test.setTimeout(COLLECTED_AND_SENT + 180_000);
test.use({ actionTimeout: 20_000 });

const ITEM = "Bank statement";
const NOTE = "This is last year's statement.";

test("a rejected document is replaced and accepted", async ({
  page,
  browser,
}) => {
  const run = Date.now().toString(36);
  const email = `reject-${run}@example.com`;
  await signUpOwner(page, {
    email: `reject-owner-${run}@example.com`,
    firm: `Reject Practice ${run}`,
    name: "Olivia Owner",
  });
  await addClient(page, `Reject ${run}`, email);

  await page.getByRole("link", { name: "New request" }).click();
  await expect(page.getByText(/^Selected:/)).toContainText(`Reject ${run}`);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Write my own checklist").check();
  await page.getByLabel("What you need").fill(ITEM);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Title").fill("Year end");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Create and send" }).click();
  await expect(page).toHaveURL(/\/requests\/[0-9a-f-]{36}$/);

  const first = await openPortal(
    browser,
    await linkFromEmail(email, PORTAL_LINK),
  );
  await uploadPdf(first.client, ITEM, "old.pdf");
  await first.context.close();

  await page.reload();
  await page.getByRole("button", { name: `Reject: ${ITEM}` }).click();
  await page.getByLabel("What should the client send instead?").fill(NOTE);
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  const emails = page.getByRole("region", { name: "Emails to the client" });
  await expect(emails.getByText("Waiting to send")).toBeVisible();
  await emails.getByRole("button", { name: `Please replace: ${ITEM}` }).click();
  await expect(
    page.frameLocator('iframe[title="Email preview"]').getByText(NOTE),
  ).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  const link = await linkFromEmail(email, PORTAL_LINK, {
    subject: /^Please replace/,
    timeout: COLLECTED_AND_SENT,
  });
  const second = await openPortal(browser, link);
  try {
    await expect(second.client.getByText(NOTE)).toBeVisible();
    await uploadPdf(second.client, ITEM, "new.pdf");

    await page.reload();
    await page.getByRole("button", { name: `Accept: ${ITEM}` }).click();
    await expect(page.getByText("Complete", { exact: true })).toBeVisible();
    await second.client.reload();
    await expect(second.client.getByText("All done.")).toBeVisible();
  } finally {
    await second.context.close();
  }
});
