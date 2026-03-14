import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { useVehicles } from "../useVehicles";
import { useAuthStore } from "../../stores/authStore";
import { useSettingsStore } from "../../stores/settingsStore";
import * as vehicles from "../../api/vehicles";

vi.mock("../../api/vehicles", () => ({
  fetchVehicles: vi.fn(),
  fetchVehicleStatus: vi.fn(),
}));

const mockFetchVehicles = vi.mocked(vehicles.fetchVehicles);
const mockFetchStatus = vi.mocked(vehicles.fetchVehicleStatus);

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return createElement(QueryClientProvider, { client: qc }, children);
}

describe("useVehicles", () => {
  beforeEach(() => {
    mockFetchVehicles.mockReset();
    mockFetchStatus.mockReset();
    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });
    useSettingsStore.setState({ pollInterval: 30_000 });
  });

  it("fetches vehicles and status in parallel", async () => {
    mockFetchVehicles.mockResolvedValue([
      { id: "v1", name: "Car", model: "EV9", year: "2025", provider: "kia" },
    ]);
    mockFetchStatus.mockResolvedValue({
      battery_percent: 80,
    } as vehicles.VehicleStatus);

    const { result } = renderHook(() => useVehicles(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toHaveLength(1);
    expect(result.current.data![0].status?.battery_percent).toBe(80);
  });

  it("returns null status on status fetch failure", async () => {
    mockFetchVehicles.mockResolvedValue([
      { id: "v1", name: "Car", model: "EV9", year: "2025", provider: "kia" },
    ]);
    mockFetchStatus.mockRejectedValue(new Error("timeout"));

    const { result } = renderHook(() => useVehicles(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data![0].status).toBeNull();
  });

  it("is disabled without token", () => {
    useAuthStore.setState({ token: null, expiresAt: null });
    const { result } = renderHook(() => useVehicles(), { wrapper });
    expect(result.current.fetchStatus).toBe("idle");
  });
});
