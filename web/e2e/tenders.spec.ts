import { expect, test } from "@playwright/test";

const folder = (page: import("@playwright/test").Page, name: string) => page.getByRole("region", { name, exact: true });

test("the list says which tenders you can bid on and what blocks the others", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Nothing blocks a bid on 3 of 24 tenders. 6 more depend on SecNumCloud.");
  await expect(folder(page, "Nothing missing").getByRole("listitem")).toHaveCount(3);
  await expect(folder(page, "Not the firm's kind of work")).toContainText("CIAS de Grand Lac");
  await expect(folder(page, "Main part isn't ours")).toContainText("Vendée Expansion");
});

test("tenders past their deadline do not count as ones you can bid on", async ({ page }) => {
  await page.route("**/api/tenders", async (route) => {
    const data = await (await route.fetch()).json();
    for (const t of data.tenders) {
      if (/^(477490|452622|451452)/.test(t.id)) Object.assign(t, { deadline: "2099-01-15", deadline_status: "open" });
    }
    await route.fulfill({ json: data });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Nothing blocks a bid on 1 of 3 open tenders. 1 more depends on SecNumCloud.");
  await expect(folder(page, "Nothing missing").getByRole("listitem")).toHaveCount(1);
  await expect(folder(page, "Deadline passed").getByRole("heading")).toBeVisible();
});

test("work that is not the firm's kind is set apart and never counted as possible", async ({ page }) => {
  await page.route("**/api/tenders", async (route) => {
    const data = await (await route.fetch()).json();
    for (const t of data.tenders) t.fit = /^(452622|467048)/.test(t.id) ? "outside" : "core";
    for (const t of data.tenders) t.lacking = [];
    await route.fulfill({ json: data });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Nothing blocks a bid on 7 of 24 tenders.");
  await expect(folder(page, "Not the firm's kind of work").getByRole("listitem")).toHaveCount(2);
  await expect(page.getByText("Not checked yet: whether")).toHaveCount(0);
});

test("counting on a partner shows the effect first, can be undone and is remembered", async ({ page }) => {
  await page.goto("/");
  const heading = page.getByRole("heading", { level: 1 });
  await folder(page, "SecNumCloud").getByRole("button", { name: "What if a partner has it?" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("3 of 24");
  await expect(dialog).toContainText("9 of 24");
  await expect(dialog).toContainText("directement par le titulaire");
  await dialog.getByRole("button", { name: "Count on a partner" }).click();
  await expect(heading).toHaveText("Nothing blocks a bid on 9 of 24 tenders, if a partner helps on 6 of them.");
  await expect(heading).toBeFocused();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(heading).toContainText("3 of 24");

  await folder(page, "SecNumCloud").getByRole("button", { name: "What if a partner has it?" }).click();
  await dialog.getByRole("button", { name: "Count on a partner" }).click();
  await page.reload();
  await expect(heading).toContainText("9 of 24");
});

test("on a small phone the partner choice is in reach without scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto("/");
  await folder(page, "SecNumCloud").getByRole("button", { name: "What if a partner has it?" }).click();
  await expect(page.getByRole("button", { name: "Count on a partner" })).toBeInViewport({ ratio: 1 });
});

test("the next tender opens from the bottom bar", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Open the next tender" }).click();
  await expect(page).toHaveURL(/\/bids\//);
  await expect(page.getByRole("heading", { level: 2 }).first()).not.toContainText("Don't bid");
});

test("the list and the tender page count the same things to do", async ({ page }) => {
  await page.goto("/");
  const row = page.getByRole("listitem").filter({ hasText: "Patentti" });
  const n = (await row.innerText()).match(/(\d+) things need you/)![1];
  await expect(row).toContainText("The firm can do part of it");
  await row.getByRole("button").click();
  await expect(page.getByRole("heading", { level: 2 }).first()).toContainText(`${n} things need you`);
});

test("a search shows matches on a phone, where the folders start closed", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  const match = page.getByRole("button", { name: /Smals/ });
  await expect(folder(page, "SecNumCloud")).toBeVisible();
  await expect(match).toBeHidden();
  await page.getByLabel("Search").fill("threat intelligence");
  await expect(match).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByLabel("Search").fill("454355");
  expect((await folder(page, "ISO/IEC 20000-1").boundingBox())!.width).toBeGreaterThan(300);
  await page.getByLabel("Search").fill("zzz");
  await expect(page.getByText("No tender matches")).toBeVisible();
});

test("the theme follows the device until you choose one", async ({ page }) => {
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  const light = await background();
  await page.emulateMedia({ colorScheme: "dark" });
  expect(await background()).not.toBe(light);
  await page.getByLabel("Theme").selectOption("light");
  await page.reload();
  await expect(page.getByLabel("Theme")).toHaveValue("light");
  expect(await background()).toBe(light);
});
