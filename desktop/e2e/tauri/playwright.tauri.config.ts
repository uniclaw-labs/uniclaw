import { defineConfig, devices } from "@playwright/test";

/**
 * Tauri E2E config — runs Playwright against the REAL Tauri desktop binary.
 *
 * This mode requires:
 * - A built Tauri binary (npm run tauri build) or tauri dev running
 * - A real vehicle-service running at 127.0.0.1:8100
 * - A headful display (Linux: Xvfb; macOS/Windows: native display)
 *
 * NOT run in standard CI — use the nightly integration workflow:
 *   npm run test:e2e:tauri
 *
 * What this catches that browser E2E cannot:
 * - Rust Tauri command implementations (acquire_oauth_token, docker_status, etc.)
 * - Fernet decryption of stored credentials
 * - tauri-plugin-store persistence across app restarts
 * - OS-level file/socket permissions
 * - Real OAuth2 flow: /oauth/token → store → refreshFromStoredCredentials()
 */
export default defineConfig({
  testDir: ".",
  testMatch: "*.tauri.ts",
  fullyParallel: false,          // Tauri window can't parallelize
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: process.env.CI ? "github" : "list",
  timeout: 60_000,
  use: {
    // Tauri dev server listens on 1420; production binary uses a custom protocol.
    baseURL: process.env.TAURI_E2E_URL ?? "http://localhost:1420",
    trace: "retain-on-failure",
    video: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  // webServer is NOT defined here — caller must start tauri dev or the binary manually.
});
