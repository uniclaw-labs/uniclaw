/**
 * E2E tests — Setup Wizard full flow.
 *
 * Validates the complete wizard: Deploy Mode → Docker check → Provider → Channels → AI → Launch.
 *
 * The wizard opens on the deploy_mode step.  You must click "Continue" to
 * advance to the docker step before clicking "Next" to reach provider selection.
 */

import { test, expect } from "./fixtures";

/** Advance past the deploy_mode step (first step). */
async function goToDockerStep(mockPage: import("@playwright/test").Page) {
  await mockPage.getByRole("button", { name: /continue/i }).click();
}

test.describe("Setup Wizard", () => {
  test.beforeEach(async ({ mockPage }) => {
    await mockPage.goto("/");
  });

  test("renders Docker check step on first load", async ({ mockPage }) => {
    // First step is deploy_mode; advance to docker step
    await goToDockerStep(mockPage);
    await expect(mockPage.getByRole("heading", { name: /docker check/i })).toBeVisible();
    await expect(mockPage.getByText(/docker is running/i)).toBeVisible();
  });

  test("advances to Provider step when Docker is ready", async ({ mockPage }) => {
    await goToDockerStep(mockPage);
    const nextBtn = mockPage.getByRole("button", { name: /next/i });
    await nextBtn.click();
    await expect(mockPage.getByText("Vehicle Provider")).toBeVisible();
  });

  test("demo mode skips provider credentials", async ({ mockPage }) => {
    await goToDockerStep(mockPage);
    // Docker → Next to reach provider step
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Select Demo Mode, then Next to advance (demo skips provider_creds)
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Should skip provider_creds and go directly to Channels
    await expect(mockPage.getByRole("heading", { name: /messaging channels/i })).toBeVisible();
  });

  test("full wizard flow reaches Launch step", async ({ mockPage }) => {
    await goToDockerStep(mockPage);
    // Docker → Next
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Select Demo Mode, then Next (demo skips provider_creds)
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    await mockPage.getByRole("button", { name: /next/i }).click();
    // Channels → Skip (none selected)
    await mockPage.getByRole("button", { name: /next|skip/i }).click();
    // AI → Skip (no key)
    await mockPage.getByRole("button", { name: /skip/i }).click();
    // Should be on Launch step
    await expect(mockPage.getByText("Review & Launch")).toBeVisible();
  });

  test("launch step shows review summary", async ({ mockPage }) => {
    await goToDockerStep(mockPage);
    await mockPage.getByRole("button", { name: /next/i }).click();
    await mockPage.getByRole("button", { name: /demo mode/i }).click();
    await mockPage.getByRole("button", { name: /next/i }).click();
    await mockPage.getByRole("button", { name: /next|skip/i }).click();
    await mockPage.getByRole("button", { name: /skip/i }).click();

    // Verify summary
    await expect(mockPage.getByText("Demo mode")).toBeVisible();
    await expect(mockPage.getByText("AI Mode")).toBeVisible();
    await expect(mockPage.getByText("Launch UniClaw")).toBeVisible();
  });

  test("back button navigates to previous step", async ({ mockPage }) => {
    await goToDockerStep(mockPage);
    // Docker → Next → Provider
    await mockPage.getByRole("button", { name: /next/i }).click();
    await expect(mockPage.getByText("Vehicle Provider")).toBeVisible();
    // Back → Docker
    await mockPage.getByRole("button", { name: /back/i }).click();
    await expect(mockPage.getByRole("heading", { name: /docker check/i })).toBeVisible();
  });

  test("tesla personal complete setup flow authenticates in setup and launches without oauth prompt at launch", async ({ mockPage }) => {
    const teslaAuthRequests: Array<Record<string, unknown>> = [];

    await mockPage.route("**/providers/tesla_personal/auth/authenticate", async (route) => {
      const rawBody = route.request().postData();
      let body: Record<string, unknown> = {};
      if (rawBody) {
        try {
          body = JSON.parse(rawBody) as Record<string, unknown>;
        } catch {
          body = {};
        }
      }
      teslaAuthRequests.push(body);

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "authenticated",
          message: "ok",
          provider_id: "tesla_personal",
        }),
      });
    });

    await mockPage.route("**/providers/tesla_personal/auth/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          otp_pending: false,
          otp_destination: null,
          login_error: null,
        }),
      });
    });

    await goToDockerStep(mockPage);
    await mockPage.getByRole("button", { name: /next/i }).click();
    await mockPage.getByRole("button", { name: /tesla \(personal account\)/i }).click();
    await mockPage.getByRole("button", { name: /next/i }).click();

    await expect(mockPage.getByRole("heading", { name: /messaging channels/i })).toBeVisible();
    await mockPage.getByRole("button", { name: /next|skip/i }).click();

    await expect(mockPage.getByRole("heading", { name: /ai mode/i })).toBeVisible();
    await mockPage.getByRole("button", { name: /next|skip/i }).click();

    await expect(mockPage.getByRole("heading", { name: /review & launch/i })).toBeVisible();
    await mockPage.getByRole("button", { name: /launch uniclaw/i }).click();

    await expect(mockPage.getByRole("heading", { name: /vehicles/i })).toBeVisible();

    expect(teslaAuthRequests.length).toBeGreaterThanOrEqual(1);
    expect(teslaAuthRequests[0]).toMatchObject({ force_oauth: true });
    for (const req of teslaAuthRequests.slice(1)) {
      expect(req).not.toHaveProperty("force_oauth");
    }
  });
});
