import { describe, it, expect, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { useSetupCheck } from "../useSetupCheck";
import { mockStore } from "../../__tests__/setup";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return createElement(QueryClientProvider, { client: qc }, children);
}

describe("useSetupCheck", () => {
  beforeEach(() => {
    mockStore.get.mockReset();
  });

  it("returns true when setup is complete", async () => {
    mockStore.get.mockResolvedValue(true);
    const { result } = renderHook(() => useSetupCheck(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBe(true);
  });

  it("returns false when setup is not complete", async () => {
    mockStore.get.mockResolvedValue(false);
    const { result } = renderHook(() => useSetupCheck(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBe(false);
  });

  it("returns false when key is missing", async () => {
    mockStore.get.mockResolvedValue(undefined);
    const { result } = renderHook(() => useSetupCheck(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toBe(false);
  });
});
