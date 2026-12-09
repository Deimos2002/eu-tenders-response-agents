import { defineConfig } from "@playwright/test";

// Needs the built app served by the API: see "Review app" in the README.
export default defineConfig({
  testDir: "e2e",
  use: { baseURL: process.env.BASE_URL ?? "http://127.0.0.1:8000" },
});
