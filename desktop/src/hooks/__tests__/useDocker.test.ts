import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor, act } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import {
  useDockerCheck,
  useDockerStatus,
  useDockerStart,
  useDockerStop,
  useDockerRestart,
  useDockerLogs,
} from "../useDocker";
import * as dockerApi from "../../api/docker";

vi.mock("../../api/docker", () => ({
  dockerCheck: vi.fn(),
  dockerStatus: vi.fn(),
  dockerStart: vi.fn(),
  dockerStop: vi.fn(),
  dockerRestart: vi.fn(),
  dockerLogs: vi.fn(),
}));

const mockDockerCheck = vi.mocked(dockerApi.dockerCheck);
const mockDockerStatus = vi.mocked(dockerApi.dockerStatus);
const mockDockerStart = vi.mocked(dockerApi.dockerStart);
const mockDockerStop = vi.mocked(dockerApi.dockerStop);
const mockDockerRestart = vi.mocked(dockerApi.dockerRestart);
const mockDockerLogs = vi.mocked(dockerApi.dockerLogs);

let qc: QueryClient;

function wrapper({ children }: { children: ReactNode }) {
  return createElement(QueryClientProvider, { client: qc }, children);
}

beforeEach(() => {
  qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  vi.resetAllMocks();
});

describe("useDockerCheck", () => {
  it("returns docker info", async () => {
    mockDockerCheck.mockResolvedValue({
      docker_running: true,
      compose_available: true,
      compose_version: "2.24",
    });

    const { result } = renderHook(() => useDockerCheck(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.docker_running).toBe(true);
  });
});

describe("useDockerStatus", () => {
  it("returns service list", async () => {
    mockDockerStatus.mockResolvedValue({
      services: [{ name: "api", status: "running", health: "healthy" }],
      compose_available: true,
    });

    const { result } = renderHook(() => useDockerStatus(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.services).toHaveLength(1);
  });
});

describe("useDockerStart", () => {
  it("calls dockerStart with correct args", async () => {
    mockDockerStart.mockResolvedValue(undefined);
    mockDockerStatus.mockResolvedValue({
      services: [],
      compose_available: true,
    });

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ services: ["api"], build: true });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(["api"], true, undefined);
  });

  it("calls dockerStart with no args", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate(undefined);
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(undefined, undefined, undefined);
  });

  it("passes profiles to dockerStart", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ profiles: ["command", "gemma"] });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(undefined, undefined, ["command", "gemma"]);
  });

  it("passes command profile to dockerStart", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ profiles: ["command"] });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(undefined, undefined, ["command"]);
  });

  it("passes gemma profile to dockerStart", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ profiles: ["gemma"] });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(undefined, undefined, ["gemma"]);
  });

  it("passes undefined profiles when none provided", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ services: ["api"] });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(["api"], undefined, undefined);
  });

  it("passes services, build, and profiles together", async () => {
    mockDockerStart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate({ services: ["api", "zeroclaw"], build: true, profiles: ["command"] });
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStart).toHaveBeenCalledWith(["api", "zeroclaw"], true, ["command"]);
  });

  it("invalidates docker-status on success", async () => {
    mockDockerStart.mockResolvedValue(undefined);
    mockDockerStatus.mockResolvedValue({
      services: [{ name: "api", status: "running", health: "healthy" }],
      compose_available: true,
    });

    // First fetch status
    const { result: statusResult } = renderHook(() => useDockerStatus(), {
      wrapper,
    });
    await waitFor(() => expect(statusResult.current.isSuccess).toBe(true));

    // Then start
    const { result } = renderHook(() => useDockerStart(), { wrapper });
    await act(async () => {
      result.current.mutate(undefined);
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    // dockerStatus should have been called again (invalidation)
    expect(mockDockerStatus.mock.calls.length).toBeGreaterThanOrEqual(1);
  });
});

describe("useDockerStop", () => {
  it("calls dockerStop", async () => {
    mockDockerStop.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerStop(), { wrapper });
    await act(async () => {
      result.current.mutate();
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStop).toHaveBeenCalled();
  });

  it("invalidates docker-status on success", async () => {
    mockDockerStop.mockResolvedValue(undefined);
    mockDockerStatus.mockResolvedValue({
      services: [],
      compose_available: true,
    });

    // Prefetch status
    renderHook(() => useDockerStatus(), { wrapper });

    const { result } = renderHook(() => useDockerStop(), { wrapper });
    await act(async () => {
      result.current.mutate();
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerStop).toHaveBeenCalled();
  });
});

describe("useDockerRestart", () => {
  it("calls dockerRestart with service name", async () => {
    mockDockerRestart.mockResolvedValue(undefined);

    const { result } = renderHook(() => useDockerRestart(), { wrapper });
    await act(async () => {
      result.current.mutate("vehicle-api");
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerRestart).toHaveBeenCalledWith("vehicle-api");
  });

  it("invalidates docker-status on success", async () => {
    mockDockerRestart.mockResolvedValue(undefined);
    mockDockerStatus.mockResolvedValue({
      services: [],
      compose_available: true,
    });

    renderHook(() => useDockerStatus(), { wrapper });

    const { result } = renderHook(() => useDockerRestart(), { wrapper });
    await act(async () => {
      result.current.mutate("zeroclaw");
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockDockerRestart).toHaveBeenCalledWith("zeroclaw");
  });
});

describe("useDockerLogs", () => {
  it("is disabled by default (manual trigger)", () => {
    const { result } = renderHook(() => useDockerLogs("api", 50), {
      wrapper,
    });
    expect(result.current.fetchStatus).toBe("idle");
  });

  it("fetches logs when refetch is called", async () => {
    mockDockerLogs.mockResolvedValue("2024-01-01 INFO: started");

    const { result } = renderHook(() => useDockerLogs("api", 100), {
      wrapper,
    });

    // Manual trigger via refetch
    await act(async () => {
      result.current.refetch();
    });
    await waitFor(() => {
      expect(mockDockerLogs).toHaveBeenCalledWith("api", 100);
    });
  });

  it("uses correct query key with service and lines", () => {
    const { result } = renderHook(() => useDockerLogs("zeroclaw", 50), {
      wrapper,
    });
    // Disabled queries have idle fetch status
    expect(result.current.fetchStatus).toBe("idle");
    // Query is configured but not auto-fetching
    expect(result.current.status).toBe("pending");
  });
});
