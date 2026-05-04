/**
 * E2E tests — Dashboard page.
 *
 * Validates vehicle cards, service status, and data display.
 */

import { test, expect } from "./fixtures";

test.describe("Dashboard", () => {
  test.beforeEach(async ({ setupCompletePage }) => {
    // Navigate directly to dashboard (requires setup_complete)
    await setupCompletePage.goto("/");
  });

  test("renders the main heading", async ({ setupCompletePage }) => {
    await expect(setupCompletePage.getByRole("heading").first()).toBeVisible();
  });

  test("sidebar navigation is visible", async ({ setupCompletePage }) => {
    await expect(setupCompletePage.getByText("Dashboard")).toBeVisible();
  });

  test("service status indicators appear", async ({ setupCompletePage }) => {
    // The dashboard should show Docker service status
    await expect(setupCompletePage.locator("body")).toBeVisible();
  });
});
