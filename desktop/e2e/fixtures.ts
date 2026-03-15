/**
 * E2E test fixtures — mock Tauri invoke bridge for browser-based testing.
 *
 * When running outside the Tauri WebView, `window.__TAURI_INVOKE__` is
 * undefined. We inject a mock that maps command names to canned responses.
 */

import { test as base, type Page } from "@playwright/test";

// ── Canned responses ─────────────────────────────────────────────────

const DOCKER_CHECK = {
  docker_running: true,
  compose_available: true,
  compose_version: "2.29.1",
};

const DOCKER_STATUS = {
  services: [
    { name: "vehicle-service", status: "running", health: "healthy" },
    { name: "zeroclaw", status: "running", health: "healthy" },
    { name: "encrypt-service", status: "exited", health: "" },
  ],
  compose_available: true,
};

const VEHICLES = [
  {
    id: "demo-ev",
    provider: "demo",
    name: "Demo EV",
    model: "Demo Electric",
    year: 2024,
    vin: "DEMO00000000001",
  },
];

const VEHICLE_STATUS = {
  battery_percent: 78,
  ev_range_miles: 215.5,
  is_charging: false,
  is_plugged_in: false,
  doors_locked: true,
  climate_on: false,
  location: { latitude: 37.7749, longitude: -122.4194 },
  last_updated: "2024-12-15T10:30:00Z",
};

const ENV_ENTRIES: Record<string, string> = {
  AI_MODE: "anthropic",
  DEMO_ENABLED: "true",
};

// ── Invoke mock ──────────────────────────────────────────────────────

type InvokeHandler = (cmd: string, args?: Record<string, unknown>) => unknown;

const defaultHandler: InvokeHandler = (cmd, args) => {
  switch (cmd) {
    case "docker_check":
      return DOCKER_CHECK;
    case "docker_status":
      return DOCKER_STATUS;
    case "docker_start":
    case "docker_stop":
    case "docker_restart":
      return undefined;
    case "docker_logs":
      return "2024-12-15 10:30:00 [INFO] Service started\n";
    case "get_vehicles":
      return VEHICLES;
    case "get_vehicle_status":
      return VEHICLE_STATUS;
    case "vehicle_command":
      return { status: "ok" };
    case "read_env_file":
      return ENV_ENTRIES;
    case "write_env_file":
      return undefined;
    case "generate_random_hex":
      return "a".repeat((args?.length as number) ?? 32);
    case "api_health_check":
      return true;
    case "get_compose_dir":
      return "/mock/compose/dir";
    default:
      return undefined;
  }
};

// ── Fixture ──────────────────────────────────────────────────────────

async function injectTauriMock(page: Page, handler: InvokeHandler = defaultHandler) {
  await page.addInitScript((handlerSource: string) => {
    // Polyfill window.__TAURI_INTERNALS__ for the @tauri-apps/api invoke path
    (window as Record<string, unknown>).__TAURI_INTERNALS__ = {
      invoke: (cmd: string, args?: Record<string, unknown>) => {
        const fn = new Function("return " + handlerSource)();
        return Promise.resolve(fn(cmd, args));
      },
      convertFileSrc: (path: string) => path,
    };
    // Also polyfill the plugin-store
    (window as Record<string, unknown>).__TAURI_PLUGIN_STORE__ = {
      get: () => Promise.resolve(null),
      set: () => Promise.resolve(),
      save: () => Promise.resolve(),
    };
  }, defaultHandler.toString());
}

export const test = base.extend<{ mockPage: Page }>({
  mockPage: async ({ page }, use) => {
    await injectTauriMock(page);
    await use(page);
  },
});

export { expect } from "@playwright/test";
export { DOCKER_CHECK, DOCKER_STATUS, VEHICLES, VEHICLE_STATUS };
