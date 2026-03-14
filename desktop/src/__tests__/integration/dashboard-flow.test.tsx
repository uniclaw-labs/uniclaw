import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import App from "../../App";
import { useAuthStore } from "../../stores/authStore";
import { useSettingsStore } from "../../stores/settingsStore";
import { mockStore } from "../setup";
import { invoke } from "@tauri-apps/api/core";

const mockInvoke = vi.mocked(invoke);

// ── Intercept real fetch for API calls ─────────────────────────────
const originalFetch = globalThis.fetch;
let mockFetch: ReturnType<typeof vi.fn>;

function createWrapper(initialEntries: string[] = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={initialEntries}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

// Helper to render the App inside the integration wrapper
function renderApp(initialEntries: string[] = ["/"]) {
  const Wrapper = createWrapper(initialEntries);
  return render(
    <Wrapper>
      <App />
    </Wrapper>,
  );
}

// ── Fake API responses ─────────────────────────────────────────────
const fakeVehicles = {
  vehicles: [
    { id: "v1", name: "My EV9", model: "EV9", year: "2025", provider: "kia" },
    { id: "v2", name: "", model: "Model 3", year: "2024", provider: "tesla" },
  ],
};

const fakeStatusV1 = {
  battery_percent: 78,
  is_charging: false,
  ev_range_miles: 210,
  doors_locked: true,
  location: { lat: 37.7749, lon: -122.4194 },
  odometer: "12345",
  charge_limits: { ac: 90, dc: 80 },
  is_plugged_in: null,
  charge_remaining_minutes: null,
  fuel_range_miles: null,
  total_range_miles: null,
  doors: null,
  engine_on: null,
  climate_on: null,
  climate_temp: null,
  defrost_on: null,
  battery_12v_percent: null,
  last_synced: null,
};

const fakeStatusV2 = {
  battery_percent: 45,
  is_charging: true,
  ev_range_miles: 120,
  doors_locked: false,
  location: null,
  odometer: null,
  charge_limits: null,
  is_plugged_in: null,
  charge_remaining_minutes: null,
  fuel_range_miles: null,
  total_range_miles: null,
  doors: null,
  engine_on: null,
  climate_on: null,
  climate_temp: null,
  defrost_on: null,
  battery_12v_percent: null,
  last_synced: null,
};

const fakeDockerStatus = {
  services: [
    { name: "vehicle-api", status: "running", health: "healthy" },
    { name: "zeroclaw", status: "running", health: "" },
  ],
  compose_available: true,
};

function setupFetchMock() {
  mockFetch = vi.fn(async (input: string | URL | Request) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;

    if (url.endsWith("/vehicles") && !url.includes("/status")) {
      return new Response(JSON.stringify(fakeVehicles), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    if (url.includes("/vehicles/v1/status")) {
      return new Response(JSON.stringify(fakeStatusV1), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    if (url.includes("/vehicles/v2/status")) {
      return new Response(JSON.stringify(fakeStatusV2), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    return new Response("Not Found", { status: 404 });
  });
  globalThis.fetch = mockFetch as unknown as typeof fetch;
}

function setupDockerMock() {
  mockInvoke.mockImplementation(async (cmd: string) => {
    if (cmd === "docker_status") return fakeDockerStatus;
    if (cmd === "docker_check") return { docker_running: true, compose_available: true };
    return null;
  });
}

describe("Dashboard integration flow", () => {
  beforeEach(() => {
    setupFetchMock();
    setupDockerMock();

    // Mark setup as complete
    mockStore.get.mockImplementation(async (key: string) => {
      if (key === "setup_complete") return true;
      if (key === "oauth_client_id") return "desktop";
      if (key === "oauth_client_secret") return "test-secret";
      return null;
    });

    // Set authenticated state
    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 300_000,
      loading: false,
      error: null,
    });

    useSettingsStore.setState({
      pollInterval: 30_000,
      autoStartDocker: false,
      composePath: "",
    });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    mockInvoke.mockReset();
    mockStore.get.mockReset();
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: null,
    });
  });

  it("renders dashboard with vehicle cards showing battery and lock data", async () => {
    renderApp();

    // Wait for vehicles to load and render
    await waitFor(() => {
      expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
    });

    // Second vehicle card
    expect(screen.getByText("2024 Tesla Model 3")).toBeInTheDocument();

    // Battery info rendered (78% for v1)
    expect(screen.getByText("78%")).toBeInTheDocument();

    // Range info rendered
    expect(screen.getByText(/210 mi/)).toBeInTheDocument();
    expect(screen.getByText(/120 mi/)).toBeInTheDocument();

    // Vehicle name subtitle
    expect(screen.getByText("My EV9")).toBeInTheDocument();
  });

  it("renders docker service cards with status indicators", async () => {
    renderApp();

    await waitFor(() => {
      expect(screen.getByText("vehicle-api")).toBeInTheDocument();
    });

    expect(screen.getByText("zeroclaw")).toBeInTheDocument();
    expect(screen.getByText("Start")).toBeInTheDocument();
    expect(screen.getByText("Stop")).toBeInTheDocument();
  });

  it("shows vehicles section and services section together", async () => {
    renderApp();

    // Wait for both vehicles and services to load
    await waitFor(() => {
      expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
    });

    expect(screen.getByText("Vehicles")).toBeInTheDocument();
    expect(screen.getByText("Services")).toBeInTheDocument();
    expect(screen.getByText("Auto-refreshing")).toBeInTheDocument();
  });

  it("redirects to setup wizard when setup not complete", async () => {
    mockStore.get.mockImplementation(async (key: string) => {
      if (key === "setup_complete") return false;
      return null;
    });

    renderApp();

    // SetupWizard renders with its sidebar heading
    await waitFor(() => {
      expect(screen.getByText("UniClaw Setup")).toBeInTheDocument();
    });
  });

  it("shows auth warning when no token", async () => {
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: "Connection refused",
    });

    renderApp();

    await waitFor(() => {
      expect(screen.getByText("Not authenticated")).toBeInTheDocument();
    });

    expect(screen.getByText(/Connection refused/)).toBeInTheDocument();
    expect(screen.getByText("Retry")).toBeInTheDocument();
  });

  it("fetches vehicles with correct token header", async () => {
    renderApp();

    await waitFor(() => {
      expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
    });

    // Verify fetch was called with Bearer token
    const vehicleCalls = mockFetch.mock.calls.filter(
      (call: unknown[]) => typeof call[0] === "string" && (call[0] as string).endsWith("/vehicles"),
    );
    expect(vehicleCalls.length).toBeGreaterThan(0);

    const fetchInit = vehicleCalls[0][1] as RequestInit;
    expect(fetchInit.headers).toBeDefined();
    expect((fetchInit.headers as Record<string, string>)["Authorization"]).toBe(
      "Bearer test-token",
    );
  });
});
