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

type NewItem = {
  title: string;
  allow_multiple?: boolean;
  expected_doc_type?: string;
};

/**
 * From the client's page: a draft "Q1 records" due in two weeks; returns its id. The wizard has
 * its own unit tests, so the draft is created with the page's session.
 */
export async function createRequest(page: Page, items: NewItem[]) {
  const clientId = page.url().split("/").at(-1) ?? "";
  const due = new Date(Date.now() + 14 * 86_400_000).toISOString().slice(0, 10);
  return page.evaluate(
    async (body) => {
      const csrf = /cf_csrf=([^;]+)/.exec(document.cookie)?.[1] ?? "";
      const response = await fetch("/api/v1/requests", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": decodeURIComponent(csrf),
        },
        body: JSON.stringify(body),
      });
      if (response.status !== 201) throw new Error(await response.text());
      const detail = (await response.json()) as { request: { id: string } };
      return detail.request.id;
    },
    { client_id: clientId, title: "Q1 records", due_date: due, items },
  );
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
