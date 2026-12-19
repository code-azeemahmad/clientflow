/**
 * The client's journey against the local stack (`make dev`; fake scanner, moto storage):
 * staff create and send a request -> the client opens the emailed link without an account, uploads a
 * PDF and says they don't have the other document -> the scan passes -> staff see the bell,
 * preview and accept -> the client sees it is all done.
 */
import { expect, test } from "@playwright/test";

import { signUpOwner } from "./support/onboarding";
import { PDF, PNG } from "./support/files";
import { linkFromEmail } from "./support/mailpit";

test.setTimeout(120_000);

test("a client uploads from the link and the practice reviews it", async ({
  page,
  browser,
}) => {
  const run = Date.now().toString(36);
  await signUpOwner(page, {
    email: `portal-owner-${run}@example.com`,
    firm: `Portal Practice ${run}`,
    name: "Olivia Owner",
  });

  await page.goto("/clients");
  await page.getByRole("button", { name: "Add client" }).click();
  await page.getByLabel("Name", { exact: true }).fill(`Acme ${run}`);
  await page.getByLabel("Email").fill(`client-${run}@example.com`);
  await page.getByRole("button", { name: "Add client" }).click();
  await expect(page).toHaveURL(/\/clients\/[0-9a-f-]{36}$/);
  const clientId = page.url().split("/").at(-1) ?? "";

  // The wizard has its own unit tests: create the draft with the page's session.
  const requestId = await page.evaluate(
    async ([client, due]) => {
      const csrf = /cf_csrf=([^;]+)/.exec(document.cookie)?.[1] ?? "";
      const response = await fetch("/api/v1/requests", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrf),
        },
        body: JSON.stringify({
          client_id: client,
          title: "Q1 records",
          due_date: due,
          items: [
            { title: "Bank statement", allow_multiple: true },
            { title: "Payroll summary" },
          ],
        }),
      });
      if (response.status !== 201) throw new Error(await response.text());
      const detail = (await response.json()) as { request: { id: string } };
      return detail.request.id;
    },
    [
      clientId,
      new Date(Date.now() + 14 * 86_400_000).toISOString().slice(0, 10),
    ] as const,
  );

  // Staff look at it as the client would, then send it.
  await page.goto(`/requests/${requestId}`);
  await page.getByRole("button", { name: "Open as client" }).click();
  await expect(page).toHaveURL(/\/p\/preview/);
  await expect(page.getByText("This is what your client sees.")).toBeVisible();
  await expect(page.getByText("Choose a file")).toHaveCount(0);
  await page.getByRole("button", { name: "Close preview" }).click();
  await expect(page).toHaveURL(new RegExp(`/requests/${requestId}$`));
  await page.getByRole("button", { name: "Send to client" }).click();
  await expect(page.getByText(/a private link/).first()).toBeVisible();
  // The real worker sends it: the link exists only in the client's inbox.
  const link = await linkFromEmail(
    `client-${run}@example.com`,
    /^\/p\/[A-Za-z0-9_-]{43}$/,
  );

  // The client: another browser, no account, a phone-sized screen.
  const context = await browser.newContext({
    viewport: { width: 360, height: 740 },
  });
  try {
    const client = await context.newPage();
    const starts: string[] = [];
    client.on("request", (request) => {
      if (request.url().endsWith("/portal/session")) starts.push(request.url());
    });
    await client.goto(link);
    const openButton = client.getByRole("button", { name: "Open my request" });
    await expect(openButton).toBeVisible();
    expect(starts).toEqual([]); // opening the link starts nothing
    await openButton.click();
    await expect(client).toHaveURL(/\/p\/request$/); // the token left the address bar
    await expect(
      client.getByRole("heading", { name: "Q1 records" }),
    ).toBeVisible();

    // No sideways scrolling on a 360 px screen.
    expect(
      await client.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);

    const statements = client.getByRole("list", {
      name: "Files for Bank statement",
    });
    await client.getByLabel("Choose a file for Bank statement").setInputFiles({
      name: "march.pdf",
      mimeType: "application/pdf",
      buffer: PDF,
    });
    await expect(statements.getByText("march.pdf")).toBeVisible();
    await expect(statements.getByText("Looks good")).toBeVisible({
      timeout: 30_000,
    });
    await client
      .getByLabel("Add another file for Bank statement")
      .setInputFiles({ name: "april.png", mimeType: "image/png", buffer: PNG });
    await expect(statements.getByText("Looks good")).toHaveCount(2, {
      timeout: 30_000,
    });

    await client
      .getByRole("button", { name: "I don't have this: Payroll summary" })
      .click();
    await client
      .getByLabel("Why don't you have it?")
      .fill("No employees this quarter.");
    await client.getByRole("button", { name: "Tell my accountant" }).click();
    await expect(client.getByText("That's everything for now.")).toBeVisible();

    // Staff: the bell, the files, a preview of each, and the review.
    await page.goto("/notifications");
    await expect(
      page.getByRole("link", { name: /Notifications, \d+ unread/ }),
    ).toBeVisible();
    await page.getByRole("link", { name: /Bank statement/ }).click();
    await expect(page).toHaveURL(new RegExp(`/requests/${requestId}$`));

    await page.getByRole("button", { name: "Preview april.png" }).click();
    const image = page.getByAltText("Preview of april.png");
    await expect(image).toBeVisible();
    await expect
      .poll(() => image.evaluate((el: HTMLImageElement) => el.naturalWidth))
      .toBeGreaterThan(0);
    await page.getByRole("button", { name: "Close" }).click();

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download march.pdf" }).click();
    expect((await download).suggestedFilename()).toBe("march.pdf");

    // The headless browser has no PDF viewer: check what the new tab is given.
    const opened = page.waitForEvent("popup");
    const served = page
      .context()
      .waitForEvent("response", (response) =>
        response.url().includes("response-content-disposition=inline"),
      );
    await page.getByRole("button", { name: /^Preview march.pdf/ }).click();
    const tab = await opened;
    const headers = (await served).headers();
    expect(headers["content-type"]).toBe("application/pdf");
    expect(headers["content-disposition"]).toMatch(/^inline;/);
    await tab.close();

    await page.getByRole("button", { name: "Accept: Bank statement" }).click();
    await expect(page.getByText("The client says:")).toBeVisible();
    await page
      .getByRole("button", { name: "Mark not needed: Payroll summary" })
      .click();
    await page
      .getByRole("button", { name: "Mark not needed", exact: true })
      .click();
    await expect(page.getByText("Complete", { exact: true })).toBeVisible();

    await client.reload();
    await expect(client.getByText("All done.")).toBeVisible();
    await client
      .getByRole("button", { name: "Sign out on this device" })
      .click();
    await expect(
      client.getByRole("heading", { name: "You're signed out" }),
    ).toBeVisible();
  } finally {
    await context.close();
  }
});
