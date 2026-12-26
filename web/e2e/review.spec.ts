import { expect, test } from "@playwright/test";

test("review a draft: check evidence, edit, get a finding, fix it, approve", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Search").fill("450105-2026");
  await page.getByRole("button", { name: /Sign&Go/ }).click();
  await expect(page.getByText("The automatic checks found no problems.")).toBeVisible();

  const details = page.getByRole("complementary", { name: "Details" });
  await page.getByRole("navigation", { name: "Requirements" }).getByRole("button", { name: /R-01/ }).click();
  await expect(page.locator(".answer")).toContainText("R-01");
  await expect(page.locator(".answer")).toBeInViewport();
  await details.getByRole("button", { name: /^Evidence / }).last().click();
  await expect(details.locator("dd").first()).toBeVisible();

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const editor = page.getByRole("textbox", { name: "Draft response" });
  const original = await editor.inputValue();
  await editor.fill(`${original}\n\nSee our project [REF-999].`);
  await page.getByRole("link", { name: "All tenders" }).click();
  await page.getByRole("dialog", { name: "Leave without saving?" }).getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Save and check" }).click();
  await expect(page.getByText(/REF-999/).first()).toBeVisible();
  await expect(page.getByRole("status").getByRole("listitem")).toHaveCount(1);

  await editor.fill(`${original}\n\nReviewed by hand.`);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("button", { name: "Approve and lock" }).click();
  await expect(page.getByText(/^Approved\./)).toBeVisible();

  await page.reload();
  await expect(page.getByText("Reviewed by hand.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
});

test("a requirement answered by a table opens on that table, not on the matrix", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Search").fill("458806-2026");
  await page.locator("li button").first().click();
  await page.getByRole("navigation", { name: "Requirements" }).getByRole("button", { name: /R-05/ }).click();
  await expect(page.locator("table.answer")).toContainText("French regional council");
  await expect(page.locator("table.answer")).toBeInViewport();
});

test("the theme choice survives a reload", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Light theme" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.getByRole("button", { name: "Dark theme" })).toBeVisible();
});
