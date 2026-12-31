import { defineConfig } from "@playwright/test";

// Needs the built app served by the API: see "Review app" in the README.
export default defineConfig({
  testDir: "e2e",
  // The page follows the visitor: these tests visit from London, web/e2e/french.spec.ts from elsewhere.
  use: { baseURL: process.env.BASE_URL ?? "http://127.0.0.1:8000", locale: "en-GB", timezoneId: "Europe/London" },
});
