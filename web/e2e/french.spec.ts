import { expect, test } from "@playwright/test";

const heading = (page: import("@playwright/test").Page) => page.getByRole("heading", { level: 1 });

for (const [who, locale, timezoneId, lang] of [
  ["a device in French", "fr-CA", "America/Toronto", "fr"], ["a visitor in France", "en-US", "Europe/Paris", "fr"],
  ["a visitor in Berlin", "de-DE", "Europe/Berlin", "en"], ["a visitor in London", "en-GB", "Europe/London", "en"]] as const) {
  test(`${who} starts in ${lang === "fr" ? "French" : "English"}`, async ({ browser, baseURL }) => {
    const page = await (await browser.newContext({ baseURL, locale, timezoneId })).newPage();
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await expect(heading(page)).toHaveText(lang === "fr" ? "Rien n'emp\u00eache de r\u00e9pondre \u00e0 3 appels d'offres sur 24. Pour 6 autres, il manque\u00a0: SecNumCloud."
      : "Nothing blocks a bid on 3 of 24 tenders. 6 more depend on SecNumCloud.");
  });
}

test("the choice of language is kept, and wins over the place", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Fran\u00e7ais" }).click();
  await expect(page).toHaveTitle("Appels d'offres");
  await page.goto("/");
  await expect(heading(page)).toContainText("Rien n'emp\u00eache");
  await page.getByRole("button", { name: "English" }).click();
  await expect(page).toHaveTitle("Bid review");
});

test.describe("in French", () => {
  test.use({ locale: "fr-FR", timezoneId: "Europe/Paris" });

  test("a whole review: open, prove, count on a partner, decide, approve", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("region", { name: "SecNumCloud", exact: true }).getByRole("button", { name: "Et si un partenaire l'a\u00a0?" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Compter sur un partenaire" }).click();
    await expect(heading(page)).toContainText("dont 6 avec l'aide d'un partenaire");
    await page.getByLabel("Rechercher").fill("454355");
    await page.getByRole("listitem").getByRole("button").first().click();
    const row = page.getByRole("region", { name: "R\u00e9pondu" }).locator("details").filter({ hasText: "R\u00e9f\u00e9rences semblables" });
    await row.locator("summary").click();
    await expect(row.getByRole("heading", { name: "Le projet r\u00e9pond" })).toBeVisible();
    await page.getByRole("button", { name: "R\u00e9pondre", exact: true }).click();
    await page.getByRole("button", { name: "Approuver" }).click();
    await page.getByRole("button", { name: "Approuver et verrouiller" }).click();
    await expect(page.getByText(/^Approuv\u00e9\. Le texte est verrouill\u00e9/)).toBeVisible();
  });

  test("no English is left on any review, and the tender keeps its own language", async ({ page, request }) => {
    test.setTimeout(120_000);
    const { tenders } = await (await request.get("/api/tenders")).json();
    for (const tender of tenders) {
      const bid = await (await request.post("/api/bids", { data: { tender_id: tender.id, live: false } })).json();
      await page.goto(`/bids/${bid.id}`);
      await expect(page.getByRole("heading", { level: 2 }).first()).toBeVisible();
      const left = await page.evaluate(() => {
        const found: string[] = [], walk = document.createTreeWalker(document.querySelector("main")!, NodeFilter.SHOW_TEXT);
        while (walk.nextNode()) { // not what the buyer or the draft says: those carry their own language or stand in quotation marks
          const said = walk.currentNode.textContent!.replace(/".*?"/gs, "");
          if (!walk.currentNode.parentElement!.closest("[lang]:not(html), .buyer") && /\b(the|and|with|firm|needs?|record|does|missing|proof|draft)\b/i.test(said)) found.push(said);
        }
        return found;
      });
      expect(left, tender.id).toEqual([]);
    }
  });
});
