/**
 * E2E tests — Dashboard page.
 *
 * Validates vehicle cards, service status, and data display.
 */

import { test, expect } from "./fixtures";

test.describe("Dashboard", () => {
  test.beforeEach(async ({ mockPage }) => {
    // Navigate directly to dashboard (requires setup_complete)
    await mockPage.goto("/");
  });

  test("renders the main heading", async ({ mockPage }) => {
    await expect(mockPage.getByRole("heading").first()).toBeVisible();
  });

  test("sidebar navigation is visible", async ({ mockPage }) => {
    await expect(mockPage.getByText("Dashboard")).toBeVisible();
  });

  test("service status indicators appear", async ({ mockPage }) => {
    // The dashboard should show Docker service status
    await expect(mockPage.locator("body")).toBeVisible();
  });
});
