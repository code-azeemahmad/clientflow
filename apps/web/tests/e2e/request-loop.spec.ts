/**
 * The whole loop against the local stack: a recurring request from a template in the wizard ->
 * the client uploads everything from the emailed link -> staff accept it all -> the request
 * completes, the client is told, and the series is stopped. The report joins with T7.1.
 */
import { expect, test } from "@playwright/test";

import {
  addClient,
  openPortal,
  thisQuarter,
  uploadPdf,
} from "./support/journey";
import { linkFromEmail, PORTAL_LINK } from "./support/mailpit";
import { signUpOwner } from "./support/onboarding";

test.setTimeout(180_000);
test.use({ actionTimeout: 20_000 });

test("a request goes from the wizard to complete", async ({
  page,
  browser,
}) => {
  const run = Date.now().toString(36);
  const email = `loop-${run}@example.com`;
  await signUpOwner(page, {
    email: `loop-owner-${run}@example.com`,
    firm: `Loop Practice ${run}`,
    name: "Olivia Owner",
  });
  await addClient(page, `Loop ${run}`, email);

  await page.getByRole("link", { name: "New request" }).click();
  await expect(page.getByText(/^Selected:/)).toContainText(`Loop ${run}`);
  await page.getByRole("button", { name: "Continue" }).click();
  await page
    .getByLabel("Template", { exact: true })
    .selectOption({ label: "UK MTD quarterly (4 items)" });
  await page.getByRole("button", { name: "Continue" }).click();

  const quarter = thisQuarter();
  await expect(page.getByLabel("Repeats")).toHaveValue("quarterly"); // the template's rhythm
  await page.getByLabel("First period starts").fill(quarter.start);
  await page.getByLabel("Due date", { exact: true }).fill(quarter.due);
  await page.getByLabel("At most (reminders)").fill("4");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Quarterly, until you stop it")).toBeVisible();
  await page.getByRole("button", { name: "Create and send" }).click();

  await expect(page).toHaveURL(/\/requests\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/Every 3 days, at most 4/)).toBeVisible();
  const emails = page.getByRole("region", { name: "Emails to the client" });
  await expect(emails.getByText("Request link")).toBeVisible();

  const { context, client } = await openPortal(
    browser,
    await linkFromEmail(email, PORTAL_LINK),
  );
  try {
    const checklist = page
      .getByRole("region", { name: "Checklist" })
      .getByRole("button", { name: /^Remove / });
    const items = (
      await checklist.evaluateAll((buttons) =>
        buttons.map((button) => button.getAttribute("aria-label") ?? ""),
      )
    ).map((label) => label.replace(/^Remove /, ""));
    expect(items).toHaveLength(4);
    for (const [index, item] of items.entries()) {
      await uploadPdf(client, item, `file-${index}.pdf`);
    }

    await page.reload();
    // Last one first: it is optional, and the last required one completes the request.
    for (const item of items.toReversed()) {
      await page
        .getByRole("button", { name: `Accept: ${item}`, exact: true })
        .click();
    }
    await expect(page.getByText("Complete", { exact: true })).toBeVisible();
    await client.reload();
    await expect(client.getByText("All done.")).toBeVisible();
    await linkFromEmail(email, PORTAL_LINK, { subject: /^All done/ });
  } finally {
    await context.close();
  }

  // The email can be read again, in a frame, without the client's link.
  await page.reload();
  await emails.getByRole("button", { name: /^All done/ }).click();
  const preview = page.frameLocator('iframe[title="Email preview"]');
  await expect(preview.getByText("not shown here")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  // The series outlives the request until somebody stops it.
  await page.goto("/recurring");
  await page.getByRole("button", { name: /^Stop: / }).click();
  await page.getByRole("button", { name: "Stop repeating" }).click();
  await expect(page.getByText("Nothing repeats yet.")).toBeVisible();
});
