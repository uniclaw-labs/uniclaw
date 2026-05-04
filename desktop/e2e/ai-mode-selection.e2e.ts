/**
 * E2E tests — AI mode selection in Setup Wizard.
 *
 * Validates the three-card AI mode selector: Cloud AI, Command, Gemma.
 */

import { test, expect } from "./fixtures";

async function navigateToAIStep(mockPage: import("@playwright/test").Page) {
  await mockPage.goto("/");
  // Step 1 (deploy_mode) → click Continue to reach docker step
  await mockPage.getByRole("button", { name: /continue/i }).click();
  // Docker step → Next to reach provider step
  await mockPage.getByRole("button", { name: /next/i }).click();
  // Select Demo mode then click Next to advance to channels
  await mockPage.getByRole("button", { name: /demo mode/i }).click();
  await mockPage.getByRole("button", { name: /next/i }).click();
  // Channels step → Skip (no channels selected) to reach AI step
  await mockPage.getByRole("button", { name: /next|skip/i }).click();
}

test.describe("AI Mode Selection", () => {
  test.beforeEach(async ({ mockPage }) => {
    await navigateToAIStep(mockPage);
  });

  test("renders all three mode cards", async ({ mockPage }) => {
    await expect(mockPage.getByText("Cloud AI")).toBeVisible();
    await expect(mockPage.getByText("Command Mode")).toBeVisible();
    await expect(mockPage.getByText("Local AI (Gemma 2B)")).toBeVisible();
  });

  test("Cloud AI is selected by default", async ({ mockPage }) => {
    // Cloud AI card is selected: the ancestor button has border-brand class
    const cloudCard = mockPage.getByRole("button").filter({ hasText: "Cloud AI" });
    await expect(cloudCard).toHaveClass(/border-brand/);
  });

  test("shows Recommended badge for Cloud AI", async ({ mockPage }) => {
    await expect(mockPage.getByText("Recommended")).toBeVisible();
  });

  test("shows Free badge for Command Mode", async ({ mockPage }) => {
    await expect(mockPage.getByText("Free")).toBeVisible();
  });

  test("shows Private badge for Gemma", async ({ mockPage }) => {
    await expect(mockPage.getByText("Private")).toBeVisible();
  });

  test("shows provider dropdown for Cloud AI mode", async ({ mockPage }) => {
    await expect(mockPage.getByRole("combobox").first()).toBeVisible();
  });

  test("hides provider dropdown when Command mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Command Mode").click();
    await expect(mockPage.getByRole("combobox")).not.toBeVisible();
  });

  test("hides provider dropdown when Gemma mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    await expect(mockPage.getByRole("combobox")).not.toBeVisible();
  });

  test("shows Skip button when Cloud AI has no key", async ({ mockPage }) => {
    await expect(mockPage.getByRole("button", { name: /skip/i })).toBeVisible();
  });

  test("shows Next button when Command mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Command Mode").click();
    await expect(mockPage.getByRole("button", { name: /next/i })).toBeVisible();
  });

  test("shows Next button when Gemma mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    await expect(mockPage.getByRole("button", { name: /next/i })).toBeVisible();
  });

  test("switching modes updates selection visual", async ({ mockPage }) => {
    // Select Command
    await mockPage.getByText("Command Mode").click();
    const commandCard = mockPage.getByRole("button").filter({ hasText: "Command Mode" });
    await expect(commandCard).toHaveClass(/border-brand/);

    // Switch to Gemma
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    const gemmaCard = mockPage.getByRole("button").filter({ hasText: "Local AI" });
    await expect(gemmaCard).toHaveClass(/border-brand/);
  });

  test("launch summary shows Command Mode", async ({ mockPage }) => {
    await mockPage.getByText("Command Mode").click();
    await mockPage.getByRole("button", { name: /next/i }).click();
    await expect(mockPage.getByText("Command Mode")).toBeVisible();
  });

  test("launch summary shows Local AI (Gemma 2B)", async ({ mockPage }) => {
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    await mockPage.getByRole("button", { name: /next/i }).click();
    await expect(mockPage.getByText("Local AI (Gemma 2B)")).toBeVisible();
  });

  test("launch summary shows cloud provider with no key", async ({ mockPage }) => {
    await mockPage.getByRole("button", { name: /skip/i }).click();
    await expect(mockPage.getByText(/no key/i)).toBeVisible();
  });
});
