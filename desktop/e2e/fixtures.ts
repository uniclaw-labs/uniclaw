/**
 * E2E test fixtures — mock Tauri invoke bridge for browser-based testing.
 *
 * When running outside the Tauri WebView, `window.__TAURI_INVOKE__` is
 * undefined. We inject a mock that maps command names to canned responses.
 */

import { test as base, type Page } from "@playwright/test";

// ── Invoke mock ──────────────────────────────────────────────────────

type InvokeHandler = (cmd: string, args?: Record<string, unknown>) => unknown;

const defaultHandler: InvokeHandler = (cmd, args) => {
  switch (cmd) {
    case "docker_check":
      return {
        docker_running: true,
        compose_available: true,
        compose_version: "2.29.1",
      };
    case "docker_status":
      return {
        services: [
          { name: "vehicle-service", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "running", health: "healthy" },
          { name: "encrypt-service", status: "exited", health: "" },
        ],
        compose_available: true,
      };
    case "docker_start":
    case "docker_stop":
    case "docker_restart":
      return undefined;
    case "docker_logs":
      return "2024-12-15 10:30:00 [INFO] Service started\n";
    case "get_vehicles":
      return [
        {
          id: "demo-ev",
          provider: "demo",
          name: "Demo EV",
          model: "Demo Electric",
          year: 2024,
          vin: "DEMO00000000001",
        },
      ];
    case "get_vehicle_status":
      return {
        battery_percent: 78,
        ev_range_miles: 215.5,
        is_charging: false,
        is_plugged_in: false,
        doors_locked: true,
        climate_on: false,
        location: { latitude: 37.7749, longitude: -122.4194 },
        last_updated: "2024-12-15T10:30:00Z",
      };
    case "vehicle_command":
      return { status: "ok" };
    case "read_env_file":
      return {
        AI_MODE: "anthropic",
        DEMO_ENABLED: "true",
      };
    case "write_env_file":
      return undefined;
    case "read_env_values":
      // Return mock OAuth desktop credentials so the wizard can acquire a token
      // during the Tesla Personal provider setup step.
      return {
        OAUTH_DESKTOP_CLIENT_ID: "e2e-client-id",
        OAUTH_DESKTOP_CLIENT_SECRET: "e2e-client-secret",
      };
    case "generate_random_hex":
      return "a".repeat((args?.length as number) ?? 32);
    case "acquire_oauth_token":
      return {
        access_token: "desktop-e2e-token",
        token_type: "Bearer",
        expires_in: 3600,
        scope: "providers:read providers:write vehicles:read vehicles:write",
      };
    case "start_tesla_oauth_window":
      return undefined;
    case "api_health_check":
      return true;
    case "get_compose_dir":
      return "/mock/compose/dir";
    case "is_project_dir_configured":
      return true;
    default:
      return undefined;
  }
};

// ── Fixture ──────────────────────────────────────────────────────────

async function injectTauriMock(page: Page, handler: InvokeHandler = defaultHandler, opts: { setupComplete?: boolean } = {}) {
  await page.addInitScript(
    ({ handlerSource, setupComplete }: { handlerSource: string; setupComplete: boolean }) => {
      const fn = new Function(`return (${handlerSource})`)() as (cmd: string, args?: Record<string, unknown>) => unknown;
      const storeByRid = new Map<number, Map<string, unknown>>();
      const storeRidByPath = new Map<string, number>();
      let nextRid = 1;

      // Pre-populate store with setup_complete if requested
      if (setupComplete) {
        const rid = nextRid++;
        storeRidByPath.set("app-state.json", rid);
        const m = new Map<string, unknown>();
        m.set("setup_complete", true);
        storeByRid.set(rid, m);
      }

    // Polyfill window.__TAURI_INTERNALS__ for the @tauri-apps/api invoke path
    (window as Record<string, unknown>).__TAURI_INTERNALS__ = {
      invoke: (cmd: string, args?: Record<string, unknown>) => {
        if (cmd === "plugin:store|load") {
          const path = String(args?.path ?? "app-state.json");
          let rid = storeRidByPath.get(path);
          if (!rid) {
            rid = nextRid++;
            storeRidByPath.set(path, rid);
            storeByRid.set(rid, new Map<string, unknown>());
          }
          return Promise.resolve(rid);
        }

        if (cmd === "plugin:store|get_store") {
          const path = String(args?.path ?? "app-state.json");
          return Promise.resolve(storeRidByPath.get(path) ?? null);
        }

        if (cmd === "plugin:store|set") {
          const rid = Number(args?.rid ?? 0);
          const key = String(args?.key ?? "");
          if (!storeByRid.has(rid)) storeByRid.set(rid, new Map<string, unknown>());
          storeByRid.get(rid)!.set(key, args?.value);
          return Promise.resolve();
        }

        if (cmd === "plugin:store|get") {
          const rid = Number(args?.rid ?? 0);
          const key = String(args?.key ?? "");
          const map = storeByRid.get(rid);
          if (map && map.has(key)) return Promise.resolve([map.get(key), true]);
          return Promise.resolve([null, false]);
        }

        if (cmd === "plugin:store|has") {
          const rid = Number(args?.rid ?? 0);
          const key = String(args?.key ?? "");
          return Promise.resolve(Boolean(storeByRid.get(rid)?.has(key)));
        }

        if (cmd === "plugin:store|delete") {
          const rid = Number(args?.rid ?? 0);
          const key = String(args?.key ?? "");
          storeByRid.get(rid)?.delete(key);
          return Promise.resolve();
        }

        if (cmd === "plugin:store|clear" || cmd === "plugin:store|reset") {
          const rid = Number(args?.rid ?? 0);
          storeByRid.set(rid, new Map<string, unknown>());
          return Promise.resolve();
        }

        if (cmd === "plugin:store|keys") {
          const rid = Number(args?.rid ?? 0);
          return Promise.resolve(Array.from(storeByRid.get(rid)?.keys() ?? []));
        }

        if (cmd === "plugin:store|values") {
          const rid = Number(args?.rid ?? 0);
          return Promise.resolve(Array.from(storeByRid.get(rid)?.values() ?? []));
        }

        if (cmd === "plugin:store|entries") {
          const rid = Number(args?.rid ?? 0);
          return Promise.resolve(Array.from(storeByRid.get(rid)?.entries() ?? []));
        }

        if (cmd === "plugin:store|length") {
          const rid = Number(args?.rid ?? 0);
          return Promise.resolve(storeByRid.get(rid)?.size ?? 0);
        }

        if (cmd === "plugin:store|reload" || cmd === "plugin:store|save") {
          return Promise.resolve();
        }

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
  }, { handlerSource: handler.toString(), setupComplete: opts.setupComplete ?? false });
}

// ── API mock routes ───────────────────────────────────────────────────

/** Map of "METHOD /path/pattern" → response body. Supports * wildcard segments. */
type ApiMockRoutes = Record<string, unknown>;

const DEFAULT_API_ROUTES: ApiMockRoutes = {
  "GET /health": { status: "ok" },
  "GET /vehicles": {
    vehicles: [
      { id: "demo-ev", name: "Demo EV", model: "Demo Electric", year: "2024", provider: "demo" },
    ],
  },
  "GET /vehicles/*/status": {
    battery_percent: 78,
    is_charging: false,
    is_plugged_in: false,
    ev_range_miles: 215.5,
    doors_locked: true,
    climate_on: false,
    location: { lat: 37.7749, lon: -122.4194 },
    last_synced: "2026-05-02T10:00:00Z",
    charge_limits: { ac: 80, dc: 100 },
    charge_remaining_minutes: null,
    engine_on: false,
    defrost_on: false,
    climate_temp: "72",
    odometer: 5000,
    tire_pressure_warning: false,
  },
  "POST /vehicles/*/lock": { status: "ok" },
  "POST /vehicles/*/unlock": { status: "ok" },
  "POST /vehicles/*/climate/start": { status: "ok" },
  "POST /vehicles/*/climate/stop": { status: "ok" },
  "POST /vehicles/*/charge/start": { status: "ok" },
  "POST /vehicles/*/charge/stop": { status: "ok" },
  "GET /providers": { providers: [{ id: "demo", type: "demo", authenticated: true }] },
  "POST /oauth/token": {
    access_token: "e2e-test-token",
    token_type: "Bearer",
    expires_in: 3600,
    scope: "vehicles:read vehicles:write providers:read providers:write",
  },
};

type TestFixtures = {
  mockPage: Page;
  setupCompletePage: Page;
  withApiMock: (overrides?: Partial<ApiMockRoutes>) => Promise<Page>;
};

export const test = base.extend<TestFixtures>({
  mockPage: async ({ page }, use) => {
    await injectTauriMock(page);
    await use(page);
  },

  /**
   * setupCompletePage — like mockPage but pre-populates the Tauri store with
   * `setup_complete = true` so the app renders the Dashboard instead of the
   * Setup Wizard.  Use this for Dashboard / post-setup tests.
   */
  setupCompletePage: async ({ page }, use) => {
    await injectTauriMock(page, defaultHandler, { setupComplete: true });
    await use(page);
  },

  /**
   * withApiMock — intercepts HTTP calls to the vehicle-service API using
   * Playwright route interception. Use this for tests that exercise the
   * frontend's fetch/React-Query layer against a realistic API response
   * without needing a live vehicle-service running.
   *
   * Usage:
   *   test("shows battery level from API", async ({ withApiMock }) => {
   *     const page = await withApiMock({
   *       "GET /vehicles/:id/status": { battery_percent: 91 },
   *     });
   *     await page.goto("/");
   *     await expect(page.getByText("91%")).toBeVisible();
   *   });
   */
  withApiMock: async ({ page }, use) => {
    const make = async (overrides: Partial<ApiMockRoutes> = {}) => {
      const routes: ApiMockRoutes = { ...DEFAULT_API_ROUTES, ...overrides };

      // Intercept all requests to the vehicle-service base URL
      await page.route("http://127.0.0.1:8100/**", async (route) => {
        const req = route.request();
        const method = req.method();
        const url = new URL(req.url());
        const path = url.pathname;

        // Match route patterns (supports * wildcard)
        for (const [pattern, body] of Object.entries(routes)) {
          const [patMethod, patPath] = pattern.split(" ");
          if (method !== patMethod) continue;
          const regex = new RegExp(
            "^" + patPath.replace(/\*/g, "[^/]+") + "$"
          );
          if (regex.test(path)) {
            await route.fulfill({
              status: 200,
              contentType: "application/json",
              body: JSON.stringify(body),
            });
            return;
          }
        }
        // Unmatched routes return 404
        await route.fulfill({ status: 404, body: JSON.stringify({ detail: "not found" }) });
      });

      await injectTauriMock(page);
      return page;
    };
    await use(make);
  },
});

export { expect } from "@playwright/test";
