/** Steps the request journeys share: a client, the portal in their own browser, an upload. */
import { expect, type Browser, type Page } from "@playwright/test";

import { PDF } from "./files";

/** Adds a client and ends on their page. */
export async function addClient(page: Page, name: string, email: string) {
  await page.goto("/clients");
  await page.getByRole("button", { name: "Add client" }).click();
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByRole("button", { name: "Add client" }).click();
  await expect(page).toHaveURL(/\/clients\/[0-9a-f-]{36}$/);
}

/** Opens the emailed link in another browser, without an account. Close the context after. */
export async function openPortal(browser: Browser, link: string) {
  const context = await browser.newContext({
    viewport: { width: 360, height: 740 },
  });
  const client = await context.newPage();
  await client.goto(link);
  await client.getByRole("button", { name: "Open my request" }).click();
  await expect(client).toHaveURL(/\/p\/request$/);
  return { context, client };
}

/** Uploads a PDF for the item and waits for the scan. */
export async function uploadPdf(client: Page, item: string, filename: string) {
  await client
    .getByLabel(`Choose a file for ${item}`)
    .or(client.getByLabel(`Add another file for ${item}`))
    .setInputFiles({
      name: filename,
      mimeType: "application/pdf",
      buffer: PDF,
    });
  await expect(
    client
      .getByRole("list", { name: `Files for ${item}` })
      .getByRole("listitem")
      .filter({ hasText: filename })
      .getByText("Looks good"),
  ).toBeVisible({ timeout: 30_000 });
}

/** "YYYY-MM-DD" of the quarter today falls in: its first day, and two weeks after its last. */
export function thisQuarter(now = new Date()) {
  const first = Math.floor(now.getUTCMonth() / 3) * 3;
  const iso = (month: number, day: number) =>
    new Date(Date.UTC(now.getUTCFullYear(), month, day))
      .toISOString()
      .slice(0, 10);
  return { start: iso(first, 1), due: iso(first + 3, 14) };
}
