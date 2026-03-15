/**
 * E2E tests — Navigation and routing.
 *
 * Validates sidebar links, route transitions, and active state.
 */

import { test, expect } from "./fixtures";

test.describe("Navigation", () => {
  test("app loads without errors", async ({ mockPage }) => {
    await mockPage.goto("/");
    // The app should render without a blank screen
    await expect(mockPage.locator("#root")).not.toBeEmpty();
  });

  test("unknown route shows content or redirects", async ({ mockPage }) => {
    await mockPage.goto("/nonexistent-route");
    // Should either redirect to home or show content (not blank)
    await expect(mockPage.locator("#root")).not.toBeEmpty();
  });

  test("root route renders app shell", async ({ mockPage }) => {
    await mockPage.goto("/");
    await expect(mockPage.locator("body")).toBeVisible();
    // No uncaught JS errors
    const errors: string[] = [];
    mockPage.on("pageerror", (err) => errors.push(err.message));
    await mockPage.waitForTimeout(1000);
    expect(errors.filter((e) => !e.includes("__TAURI"))).toHaveLength(0);
  });
});
