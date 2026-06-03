import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import App from "../../App";
import { useAuthStore } from "../../stores/authStore";
import { mockStore } from "../setup";
import { invoke } from "@tauri-apps/api/core";

const mockInvoke = vi.mocked(invoke);

const originalFetch = globalThis.fetch;
let mockFetch: ReturnType<typeof vi.fn>;

function createWrapper(initialEntries: string[]) {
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

function renderApp(initialEntries: string[]) {
  const Wrapper = createWrapper(initialEntries);
  return render(
    <Wrapper>
      <App />
    </Wrapper>,
  );
}

const vehicleSummary = {
  vehicles: [
    { id: "ev9", name: "Ishan", model: "EV9", year: "2025", provider: "kia" },
  ],
};

const vehicleStatus = {
  battery_percent: 85,
  is_charging: false,
  ev_range_miles: 230.5,
  doors_locked: true,
  location: { lat: 37.7749, lon: -122.4194 },
  odometer: "8500",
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

let commandCalls: Array<{ url: string; method: string }> = [];

function setupMocks() {
  commandCalls = [];

  mockFetch = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const method = init?.method ?? "GET";

    // Track POST calls (commands)
    if (method === "POST") {
      commandCalls.push({ url, method });
      if (url.endsWith("/vehicles/ev9/intent")) {
        return new Response(
          JSON.stringify({
            intent_id: "intent-1",
            policy: "owner_confirm",
            expires_in: 60,
            status: "pending",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      if (url.endsWith("/vehicles/ev9/intent/intent-1/approve")) {
        return new Response(
          JSON.stringify({
            confirm_token: "ct-1",
            expires_in: 60,
            policy: "owner_confirm",
            status: "approved",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ status: "ok", message: "Command sent" }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }

    if (url.endsWith("/vehicles") && !url.includes("/status")) {
      return new Response(JSON.stringify(vehicleSummary), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    if (url.includes("/vehicles/ev9/status")) {
      return new Response(JSON.stringify(vehicleStatus), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    return new Response("Not Found", { status: 404 });
  });

  globalThis.fetch = mockFetch as unknown as typeof fetch;

  mockInvoke.mockImplementation(async (cmd: string) => {
    if (cmd === "is_project_dir_configured") return true;
    if (cmd === "docker_status") {
      return { services: [], compose_available: true };
    }
    if (cmd === "docker_check") {
      return { docker_running: true, compose_available: true };
    }
    return null;
  });

  mockStore.get.mockImplementation(async (key: string) => {
    if (key === "setup_complete") return true;
    return null;
  });

  useAuthStore.setState({
    token: "test-token",
    expiresAt: Date.now() + 300_000,
    loading: false,
    error: null,
  });
}

describe("Vehicle detail integration flow", () => {
  beforeEach(() => {
    setupMocks();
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

  it("renders vehicle detail page with status grid", async () => {
    renderApp(["/vehicles/ev9"]);

    // Vehicle heading
    await waitFor(() => {
      expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
    });

    // Vehicle name
    expect(screen.getByText("Ishan")).toBeInTheDocument();

    // Battery gauge
    expect(screen.getByText("85%")).toBeInTheDocument();

    // Range
    expect(screen.getByText(/231/)).toBeInTheDocument(); // Math.round(230.5)

    // Odometer
    expect(screen.getByText(/8,500/)).toBeInTheDocument();

    // Location
    expect(screen.getByText(/37\.77490/)).toBeInTheDocument();

    // Charge limits
    expect(screen.getByText(/AC: 90%/)).toBeInTheDocument();
    expect(screen.getByText(/DC: 80%/)).toBeInTheDocument();
  });

  it("renders all command buttons", async () => {
    renderApp(["/vehicles/ev9"]);

    await waitFor(() => {
      expect(screen.getByText("Lock")).toBeInTheDocument();
    });

    expect(screen.getByText("Unlock")).toBeInTheDocument();
    expect(screen.getByText("Climate On")).toBeInTheDocument();
    expect(screen.getByText("Climate Off")).toBeInTheDocument();
    expect(screen.getByText("Start Charge")).toBeInTheDocument();
    expect(screen.getByText("Stop Charge")).toBeInTheDocument();
    expect(screen.getByText("Refresh")).toBeInTheDocument();
  });

  it("sends lock command when clicking Lock button", async () => {
    const user = userEvent.setup();
    renderApp(["/vehicles/ev9"]);

    await waitFor(() => {
      expect(screen.getByText("Lock")).toBeInTheDocument();
    });

    await user.click(screen.getByText("Lock"));

    await waitFor(() => {
      expect(commandCalls.length).toBe(3);
    });

    expect(commandCalls[0].url).toContain("/vehicles/ev9/intent");
    expect(commandCalls[1].url).toContain("/vehicles/ev9/intent/intent-1/approve");
    expect(commandCalls[2].url).toContain("/vehicles/ev9/lock");
    expect(commandCalls[2].method).toBe("POST");

    // Success feedback
    await waitFor(() => {
      expect(screen.getByText("Command sent")).toBeInTheDocument();
    });
  });

  it("shows loading state initially", async () => {
    // Override fetch to never resolve — keeps vehicle query in loading state
    globalThis.fetch = vi.fn(() => new Promise(() => {})) as unknown as typeof fetch;

    renderApp(["/vehicles/ev9"]);

    // SetupGuard passes (setup_complete=true + token), then VehicleDetail loading shows
    await waitFor(() => {
      expect(screen.getByText("Loading...")).toBeInTheDocument();
    });
  });

  it("shows locked door indicator for locked vehicle", async () => {
    renderApp(["/vehicles/ev9"]);

    await waitFor(() => {
      expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
    });

    // DoorDiagram should show "Locked"
    expect(screen.getByText("Locked")).toBeInTheDocument();
  });
});
