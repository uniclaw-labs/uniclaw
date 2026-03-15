/**
 * E2E tests — Setup Wizard full flow.
 *
 * Validates the complete wizard: Docker check → Provider → Channels → AI → Launch.
 */

import { test, expect } from "./fixtures";

test.describe("Setup Wizard", () => {
  test.beforeEach(async ({ mockPage }) => {
    await mockPage.goto("/");
  });

  test("renders Docker check step on first load", async ({ mockPage }) => {
    await expect(mockPage.getByText("Docker")).toBeVisible();
    await expect(mockPage.getByText("Docker Desktop")).toBeVisible();
  });

  test("advances to Provider step when Docker is ready", async ({ mockPage }) => {
    const nextBtn = mockPage.getByRole("button", { name: /next/i });
    await nextBtn.click();
    await expect(mockPage.getByText("Vehicle Provider")).toBeVisible();
  });

  test("demo mode skips provider credentials", async ({ mockPage }) => {
    // Docker → Next
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Select Demo Mode
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    // Should skip to Channels (no provider_creds step for demo)
    await expect(mockPage.getByText("Channels")).toBeVisible();
  });

  test("full wizard flow reaches Launch step", async ({ mockPage }) => {
    // Docker → Next
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Provider → Demo Mode
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    // Channels → Skip (none selected)
    await mockPage.getByRole("button", { name: /next|skip/i }).click();
    // AI → Skip (no key)
    await mockPage.getByRole("button", { name: /skip/i }).click();
    // Should be on Launch step
    await expect(mockPage.getByText("Review & Launch")).toBeVisible();
  });

  test("launch step shows review summary", async ({ mockPage }) => {
    // Navigate to launch
    await mockPage.getByRole("button", { name: /next/i }).click();
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    await mockPage.getByRole("button", { name: /next|skip/i }).click();
    await mockPage.getByRole("button", { name: /skip/i }).click();

    // Verify summary
    await expect(mockPage.getByText("Demo mode")).toBeVisible();
    await expect(mockPage.getByText("AI Mode")).toBeVisible();
    await expect(mockPage.getByText("Launch UniClaw")).toBeVisible();
  });

  test("back button navigates to previous step", async ({ mockPage }) => {
    // Docker → Next → Provider
    await mockPage.getByRole("button", { name: /next/i }).click();
    await expect(mockPage.getByText("Vehicle Provider")).toBeVisible();
    // Back → Docker
    await mockPage.getByRole("button", { name: /back/i }).click();
    await expect(mockPage.getByText("Docker")).toBeVisible();
  });
});
