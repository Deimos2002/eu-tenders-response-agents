import { expect, test, type Page } from "@playwright/test";

const part = (page: Page, name: string | RegExp) => page.getByRole("region", { name });

async function open(page: Page, id: string) {
  await page.goto("/");
  await page.getByLabel("Search").fill(id);
  await page.getByRole("listitem").getByRole("button").first().click();
  await expect(page).toHaveURL(/\/bids\//);
}

test("a review opens with what is missing, in words, and a question ready for the buyer", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await open(page, "458806-2026");
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText("ISO 14001");
  const missing = part(page, /^Missing/);
  await missing.locator("summary").first().click();
  await expect(missing).toContainText("The firm does not hold");
  await missing.getByRole("button", { name: "Copy the question" }).click();
  await expect(missing.getByRole("button", { name: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("subcontractor");
});

test("an answer opens on its passage and names the projects that prove it, without codes", async ({ page }) => {
  await open(page, "458806-2026");
  const row = part(page, /^Answered/).locator("details").filter({ hasText: "Similar past projects" });
  await row.locator("summary").click();
  await expect(row.locator("table")).toContainText("European Union agency");
  await expect(row).toContainText("European Union agency, 2024");
  expect(await page.locator("main").innerText()).not.toMatch(/\b(R|REF|CV|MET|CERT)-\d+\b/);
});

test("on a phone a table reads row by row, each cell with its heading, without sideways scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "458806-2026");
  const row = part(page, /^Answered/).locator("details").filter({ hasText: "Similar past projects" });
  await row.locator("summary").click();
  const table = row.locator("table");
  expect(await table.evaluate((t) => t.scrollWidth <= t.clientWidth)).toBe(true);
  expect(await table.locator("td").nth(1).evaluate((c) => getComputedStyle(c, "::before").content)).toContain("Year and duration");
});

test("a criterion the notice does not explain is not shown as answered", async ({ page }) => {
  await open(page, "465096-2026");
  await expect(part(page, /^Needs you/)).toContainText("Criterion we can't see");
  await expect(part(page, /^Answered/)).not.toContainText("Criterion we can't see");
});

test("a claim that no record supports is pointed out beside its sentence", async ({ page }) => {
  await open(page, "476811-2026");
  const claim = part(page, /^Needs you/).locator("details").filter({ hasText: "No proof for this claim" }).first();
  await claim.locator("summary").click();
  await expect(claim).toContainText("Where it stands");
  await expect(claim.getByRole("button", { name: "Edit this answer" })).toBeVisible();
});

test("work the firm does not do says so first, and a draft is written only when asked", async ({ page }) => {
  const asked: unknown[] = [];
  await page.route("**/api/bids/*", async (route) => {
    const bid = await (await route.fetch()).json();
    const items = [{ item: "Radar maintenance", main: true, who: "nobody", record_ids: [], why: "No radar work in the records." }];
    await route.fulfill({ json: { ...bid, draft: "", buyer_draft: "", warnings: [], decision: { verdict: "go", blockers: [], fit: { verdict: "outside", items } } } });
  });
  let left = 0;
  await page.route("**/api/tenders", async (route) => { await route.fulfill({ json: { ...(await (await route.fetch()).json()), live_runs_left: left } }); });
  await open(page, "468315-2026");
  await page.reload();
  await expect(page.getByRole("heading", { level: 2 }).first()).toHaveText("Don't bid: this isn't the firm's kind of work.");
  await expect(page.getByText("No radar work in the records.")).toBeVisible();
  await page.setViewportSize({ width: 320, height: 640 });
  await expect(page.getByText("No radar work in the records.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
  await expect(page.getByText("Writing new drafts is switched off right now.")).toBeVisible();
  left = 1;
  await page.reload();
  await page.route("**/api/bids", async (route) => { asked.push(route.request().postDataJSON()); await route.fulfill({ status: 429, json: { detail: "No live runs left today" } }); });
  await page.getByRole("button", { name: "Write a draft anyway" }).click();
  await expect(page.getByRole("alert")).toContainText("No live runs left today");
  expect(asked).toEqual([{ tender_id: "468315-2026", live: true, draft_anyway: true }]);
});

test("a small part nobody can do is said, and does not stop the bid", async ({ page }) => {
  await page.route("**/api/bids/*", async (route) => {
    const bid = await (await route.fetch()).json();
    const items = [{ item: "Website maintenance", main: true, who: "ours", record_ids: ["REF-015"], why: "Same work." },
      { item: "Penetration tests", main: false, who: "nobody", record_ids: [], why: "No such test in the records." }];
    await route.fulfill({ json: { ...bid, lacking: [], decision: { verdict: "go", blockers: [], fit: { verdict: "core", items } } } });
  });
  await open(page, "468315-2026");
  await page.reload();
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText("The firm can do the main work, but nobody can do 1 smaller part.");
});

test("a main part nobody can do comes first, with the reason, and is still your choice", async ({ page }) => {
  await open(page, "476811-2026");
  await expect(page.getByRole("heading", { level: 2 }).first()).toHaveText("Don't bid alone: nobody at the firm can do a main part of the work.");
  await expect(page.locator(".verdict")).toContainText("ready-made SaaS");
  await expect(page.locator(".verdict")).toContainText("sells no finished SaaS product");
  await expect(page.getByRole("button", { name: "Bid", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Read the response" })).toBeVisible();
});

test("read, edit, get a finding, fix it, approve", async ({ page }) => {
  await open(page, "450105-2026");
  await page.getByRole("button", { name: "Read the response" }).click();
  const reading = page.getByRole("dialog", { name: "What the buyer gets" });
  await expect(reading.getByRole("link", { name: "Download for Word" })).toHaveAttribute("href", /export\.docx$/);
  await reading.getByRole("button", { name: "Edit the text" }).click();

  const editor = page.getByRole("textbox", { name: "Text of the response" });
  const original = await editor.inputValue();
  await editor.fill(`${original}\n\nSee our project [REF-999].`);
  await page.getByRole("link", { name: "All tenders" }).click();
  await page.getByRole("dialog", { name: "Leave without saving?" }).getByRole("button", { name: "Close" }).click();
  await page.getByRole("button", { name: "Save and check" }).click();
  await expect(part(page, /^Needs you/)).toContainText("REF-999");

  await page.getByRole("button", { name: "Read the response" }).click();
  await page.getByRole("button", { name: "Edit the text" }).click();
  await editor.fill(`${original}\n\nReviewed by hand.`);
  await page.getByRole("button", { name: "Save and check" }).click();
  await expect(part(page, /^Needs you/)).not.toContainText("REF-999");
  await page.getByRole("button", { name: "Bid", exact: true }).click();
  await page.getByRole("button", { name: "Approve" }).click();
  await page.getByRole("button", { name: "Approve and lock" }).click();
  await expect(page.getByText(/^Approved\./)).toBeVisible();

  await page.reload();
  await page.getByRole("button", { name: "Read the response" }).click();
  await expect(page.getByText("Reviewed by hand.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit the text" })).toHaveCount(0);
});
