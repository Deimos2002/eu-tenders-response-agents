import { expect, test } from "@playwright/test";

test("review a draft: check evidence, edit, get a finding, fix it, approve", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Search").fill("450105-2026");
  await page.getByRole("button", { name: "Review draft" }).click();
  await expect(page.getByText("The automatic checks found no problems.")).toBeVisible();

  await page.getByRole("button", { name: /^Evidence / }).first().click();
  await expect(page.getByRole("dialog").locator("dd").first()).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  const editor = page.getByRole("textbox", { name: "Draft response" });
  const original = await editor.inputValue();
  await editor.fill(`${original}\n\nSee our project [REF-999].`);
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
