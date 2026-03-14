import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { useProviders } from "../useProviders";
import { useAuthStore } from "../../stores/authStore";
import * as providers from "../../api/providers";

vi.mock("../../api/providers", () => ({
  fetchProviders: vi.fn(),
}));

const mockFetchProviders = vi.mocked(providers.fetchProviders);

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return createElement(QueryClientProvider, { client: qc }, children);
}

describe("useProviders", () => {
  beforeEach(() => {
    mockFetchProviders.mockReset();
    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });
  });

  it("fetches providers when token exists", async () => {
    mockFetchProviders.mockResolvedValue([
      {
        id: "p1",
        type: "kia",
        authenticated: true,
        otp_pending: false,
        vehicle_count: 1,
      },
    ]);

    const { result } = renderHook(() => useProviders(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toHaveLength(1);
  });

  it("is disabled without token", () => {
    useAuthStore.setState({ token: null, expiresAt: null });
    const { result } = renderHook(() => useProviders(), { wrapper });
    expect(result.current.fetchStatus).toBe("idle");
  });
});
