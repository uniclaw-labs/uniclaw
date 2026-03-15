/**
 * E2E tests — AI mode selection in Setup Wizard.
 *
 * Validates the three-card AI mode selector: Anthropic, Command, Gemma.
 */

import { test, expect } from "./fixtures";

async function navigateToAIStep(mockPage: import("@playwright/test").Page) {
  await mockPage.goto("/");
  await mockPage.getByRole("button", { name: /next/i }).click();
  await mockPage.getByRole("button", { name: /demo mode/i }).click();
  await mockPage.getByRole("button", { name: /next|skip/i }).click();
}

test.describe("AI Mode Selection", () => {
  test.beforeEach(async ({ mockPage }) => {
    await navigateToAIStep(mockPage);
  });

  test("renders all three mode cards", async ({ mockPage }) => {
    await expect(mockPage.getByText("Anthropic Claude")).toBeVisible();
    await expect(mockPage.getByText("Command Mode")).toBeVisible();
    await expect(mockPage.getByText("Local AI (Gemma 2B)")).toBeVisible();
  });

  test("Anthropic is selected by default", async ({ mockPage }) => {
    const anthropicCard = mockPage.getByText("Anthropic Claude").locator("../..");
    await expect(anthropicCard).toHaveClass(/border-brand/);
  });

  test("shows Recommended badge for Anthropic", async ({ mockPage }) => {
    await expect(mockPage.getByText("Recommended")).toBeVisible();
  });

  test("shows Free badge for Command Mode", async ({ mockPage }) => {
    await expect(mockPage.getByText("Free")).toBeVisible();
  });

  test("shows Private badge for Gemma", async ({ mockPage }) => {
    await expect(mockPage.getByText("Private")).toBeVisible();
  });

  test("shows API key field for Anthropic mode", async ({ mockPage }) => {
    await expect(mockPage.getByText(/sk-ant/)).toBeVisible();
  });

  test("hides API key field when Command mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Command Mode").click();
    await expect(mockPage.getByText(/sk-ant/)).not.toBeVisible();
  });

  test("hides API key field when Gemma mode selected", async ({ mockPage }) => {
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    await expect(mockPage.getByText(/sk-ant/)).not.toBeVisible();
  });

  test("shows Skip button when Anthropic has no key", async ({ mockPage }) => {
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
    const commandCard = mockPage.getByText("Command Mode").locator("../..");
    await expect(commandCard).toHaveClass(/border-brand/);

    // Switch to Gemma
    await mockPage.getByText("Local AI (Gemma 2B)").click();
    const gemmaCard = mockPage.getByText("Local AI (Gemma 2B)").locator("../..");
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

  test("launch summary shows Anthropic Claude (no key)", async ({ mockPage }) => {
    await mockPage.getByRole("button", { name: /skip/i }).click();
    await expect(mockPage.getByText("Anthropic Claude (no key)")).toBeVisible();
  });
});
