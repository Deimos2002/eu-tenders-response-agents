import { expect, test, type Page } from "@playwright/test";

const part = (page: Page, name: string | RegExp) => page.getByRole("region", { name });

async function open(page: Page, id: string) {
  await page.goto("/");
  await page.getByLabel("Search").fill(id);
  await page.getByRole("listitem").getByRole("button").first().click();
  await expect(page).toHaveURL(/\/bids\//);
  await expect(page.getByRole("heading", { level: 2 }).first()).toBeVisible();
}

const answer = (page: Page, name: string) => page.locator("details").filter({ has: page.locator("summary strong", { hasText: name }) }).first();

test("one answer is edited in place, checked, and can be put back", async ({ page }) => {
  await open(page, "454355-2026");
  const row = answer(page, "Personal data (GDPR)");
  await row.locator("summary").click();
  await row.getByRole("button", { name: "Edit this answer" }).click();
  const box = row.getByRole("textbox", { name: "Edit this answer" });
  await expect(box).toBeFocused();
  const before = await box.inputValue();
  await box.fill(`${before} See also [REF-999].`);
  await expect(page.getByRole("button", { name: "Bid", exact: true })).toBeDisabled();
  await row.getByRole("button", { name: "Save and check" }).click();
  await expect(page.getByText(/^Saved, but/)).toContainText("REF-999"); // said where you are, not only in its folder
  await expect(part(page, /^Needs you/)).toContainText("REF-999");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByText("REF-999")).toHaveCount(0);
});

test("an answer spread over the whole response says so", async ({ page }) => {
  await open(page, "450105-2026");
  const row = answer(page, "Pertinence de l'organisation");
  await row.locator("summary").click();
  await expect(row).toContainText("The whole response answers this");
  await row.getByRole("button", { name: "Read the response" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test("on a computer the answer stands beside its proof, and Save stays in view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await open(page, "450105-2026");
  const row = answer(page, "Similar past projects");
  await row.locator("summary").click();
  const left = (await row.getByRole("heading", { name: "The draft answers" }).boundingBox())!, right = (await row.getByRole("heading", { name: "What the firm's records say" }).boundingBox())!;
  expect(Math.abs(left.y - right.y)).toBeLessThan(4);
  expect(right.x).toBeGreaterThan(left.x + 200);
  const table = row.locator(".prose table");
  expect(await table.evaluate((t) => t.scrollWidth - t.clientWidth)).toBeLessThanOrEqual(1); // nothing cut off
  await page.setViewportSize({ width: 390, height: 700 });
  await row.getByRole("button", { name: "Edit this answer" }).click();
  await row.getByRole("textbox").evaluate((b) => b.scrollIntoView({ block: "start" }));
  await expect(row.getByRole("button", { name: "Save and check" })).toBeInViewport({ ratio: 1 });
});

test("leaving with an answer half edited asks first", async ({ page }) => {
  await open(page, "454355-2026");
  const row = answer(page, "Personal data (GDPR)");
  await row.locator("summary").click();
  await row.getByRole("button", { name: "Edit this answer" }).click();
  await row.getByRole("textbox").fill("Changed.");
  await page.getByRole("link", { name: "All tenders" }).click();
  await expect(page.getByRole("dialog", { name: "Leave without saving?" })).toBeVisible();
});

test("a tender opens again where you left it, and can be started again", async ({ page }) => {
  await open(page, "454355-2026");
  const address = page.url();
  const row = answer(page, "Personal data (GDPR)");
  await row.locator("summary").click();
  await row.getByRole("button", { name: "Edit this answer" }).click();
  const box = row.getByRole("textbox");
  await box.fill(`${await box.inputValue()} My own words.`);
  await row.getByRole("button", { name: "Save and check" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();

  await open(page, "454355-2026");
  expect(page.url()).toBe(address);
  await answer(page, "Personal data (GDPR)").locator("summary").click();
  await expect(answer(page, "Personal data (GDPR)")).toContainText("My own words.");

  await page.getByRole("button", { name: "Start again" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Drop my work" }).click();
  await expect(page).not.toHaveURL(address);
  await expect(page.locator("main")).not.toContainText("My own words.");
});

test("a review that was deleted is replaced instead of failing", async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => localStorage.setItem("work", JSON.stringify({ "454355-2026": { bid: "00000000-0000-4000-8000-000000000000" } })));
  await open(page, "454355-2026");
  expect(page.url()).not.toContain("00000000-0000");
});

test("Bid or No bid is kept, shown in the list, changes the next tender, and can be changed", async ({ page }) => {
  await page.goto("/");
  const next = page.getByText(/^Next to decide:/);
  const first = await next.textContent();
  await page.getByRole("button", { name: "Open the next tender" }).click();
  await page.getByRole("button", { name: "No bid" }).click();
  await expect(page.getByText("You chose not to bid.")).toBeFocused(); // not a button: a double tap must not press the next one
  await page.getByRole("link", { name: "All tenders" }).click();
  await expect(next).not.toHaveText(first!);
  await expect(page.getByRole("listitem").filter({ hasText: "Not bidding" })).toHaveCount(1);
  await page.getByRole("listitem").filter({ hasText: "Not bidding" }).getByRole("button").first().click();
  await page.getByRole("button", { name: "Change" }).click();
  await page.getByRole("button", { name: "Bid", exact: true }).click();
  await expect(page.getByRole("button", { name: "Approve" })).toBeVisible();
});

test("people you already put on another bid are pointed out", async ({ page }) => {
  await open(page, "454355-2026");
  await expect(page.getByText("People already on other bids")).toHaveCount(0);
  await page.getByRole("button", { name: "Bid", exact: true }).click();
  await open(page, "458806-2026");
  const row = answer(page, "People already on other bids");
  await row.locator("summary").click();
  await expect(row).toContainText("Karim Delaunoy");
  await expect(row).toContainText("Chartres Métropole");
});
