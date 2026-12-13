import { expect, test } from "@playwright/test";

test("landing page loads with the product heading", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByRole("heading", { level: 1, name: "ClientFlow" }),
  ).toBeVisible();
});
