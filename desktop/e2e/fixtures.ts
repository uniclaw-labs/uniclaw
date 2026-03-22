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
      return {};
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
    default:
      return undefined;
  }
};

// ── Fixture ──────────────────────────────────────────────────────────

async function injectTauriMock(page: Page, handler: InvokeHandler = defaultHandler) {
  await page.addInitScript((handlerSource: string) => {
    const fn = new Function(`return (${handlerSource})`)() as (cmd: string, args?: Record<string, unknown>) => unknown;
    const storeByRid = new Map<number, Map<string, unknown>>();
    const storeRidByPath = new Map<string, number>();
    let nextRid = 1;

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
  }, handler.toString());
}

export const test = base.extend<{ mockPage: Page }>({
  mockPage: async ({ page }, use) => {
    await injectTauriMock(page);
    await use(page);
  },
});

export { expect } from "@playwright/test";
