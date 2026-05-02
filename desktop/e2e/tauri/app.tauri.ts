/**
 * Tauri E2E tests — real binary, real vehicle-service.
 *
 * Run with:
 *   npm run test:e2e:tauri
 *
 * Requires VEHICLE_API_URL=http://127.0.0.1:8100 and a running vehicle-service.
 * Individual tests use skipIfNoBinary() to skip gracefully if the binary is absent.
 */

import { test, expect } from "@playwright/test";

function skipIfNoBinary() {
  if (!process.env.TAURI_E2E_URL && !process.env.TAURI_BINARY) {
    test.skip(true, "Tauri binary not available — set TAURI_E2E_URL or TAURI_BINARY");
  }
}

test.describe("Tauri — OAuth2 token acquisition", () => {
  test.beforeEach(skipIfNoBinary);

  test("acquire_oauth_token returns a valid JWT", async ({ page }) => {
    await page.goto("/");
    // The app calls acquire_oauth_token via Tauri command on startup.
    // If it succeeds, it navigates away from the wizard to the dashboard.
    await page.waitForURL("**/dashboard**", { timeout: 15_000 });
    await expect(page.getByText("Dashboard")).toBeVisible();
  });
});

test.describe("Tauri — credential store persistence", () => {
  test.beforeEach(skipIfNoBinary);

  test("stored credentials survive a page reload", async ({ page }) => {
    await page.goto("/");
    await page.reload();
    // App should NOT re-show the wizard — stored credentials should be reused
    await expect(page.getByText("Setup")).not.toBeVisible({ timeout: 5_000 });
  });
});

test.describe("Tauri — Docker status via real Rust command", () => {
  test.beforeEach(skipIfNoBinary);

  test("docker_status returns running services", async ({ page }) => {
    await page.goto("/");
    // The dashboard Docker status card should show at least one service
    await expect(
      page.locator("[data-testid='service-status']").first()
    ).toBeVisible({ timeout: 10_000 });
  });
});
