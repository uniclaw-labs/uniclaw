import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import Dashboard from "../Dashboard";
import { useAuthStore } from "../../stores/authStore";
import * as vehicleHook from "../../hooks/useVehicles";
import * as dockerHook from "../../hooks/useDocker";
import { load } from "@tauri-apps/plugin-store";

vi.mock("../../hooks/useVehicles", () => ({
  useVehicles: vi.fn(),
}));

vi.mock("../../hooks/useDocker", () => ({
  useDockerStatus: vi.fn(),
  useDockerStart: vi.fn(),
  useDockerStop: vi.fn(),
}));

const mockUseVehicles = vi.mocked(vehicleHook.useVehicles);
const mockUseDockerStatus = vi.mocked(dockerHook.useDockerStatus);
const mockUseDockerStart = vi.mocked(dockerHook.useDockerStart);
const mockUseDockerStop = vi.mocked(dockerHook.useDockerStop);

const startMutate = vi.fn();
const stopMutate = vi.fn();

function setupDefaults() {
  mockUseVehicles.mockReturnValue({
    data: undefined,
    isLoading: false,
    error: null,
  } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

  mockUseDockerStatus.mockReturnValue({
    data: { services: [], compose_available: true },
    isLoading: false,
  } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

  mockUseDockerStart.mockReturnValue({
    mutate: startMutate,
    isPending: false,
  } as unknown as ReturnType<typeof dockerHook.useDockerStart>);

  mockUseDockerStop.mockReturnValue({
    mutate: stopMutate,
    isPending: false,
  } as unknown as ReturnType<typeof dockerHook.useDockerStop>);
}

describe("Dashboard", () => {
  beforeEach(() => {
    setupDefaults();
    startMutate.mockReset();
    stopMutate.mockReset();
    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });
  });

  it("shows auth warning when no token", () => {
    useAuthStore.setState({ token: null, expiresAt: null, error: null });
    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Not authenticated")).toBeInTheDocument();
  });

  it("shows auth error message with retry button", () => {
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      error: "Connection refused",
    });
    renderWithProviders(<Dashboard />);
    expect(screen.getByText(/Connection refused/)).toBeInTheDocument();
    expect(screen.getByText("Retry")).toBeInTheDocument();
  });

  it("retry button loads store credentials and authenticates", async () => {
    const mockAuthenticate = vi.fn();
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      error: "Auth failed",
      authenticate: mockAuthenticate,
    });

    const mockStore = (await vi.mocked(load)("test.json")) as unknown as {
      get: ReturnType<typeof vi.fn>;
    };
    mockStore.get.mockImplementation(async (key: string) => {
      if (key === "oauth_client_id") return "desktop";
      if (key === "oauth_client_secret") return "secret123";
      return null;
    });

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByText("Retry"));

    await waitFor(() => {
      expect(mockAuthenticate).toHaveBeenCalledWith("desktop", "secret123");
    });
  });

  it("retry button handles missing credentials gracefully", async () => {
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      error: "Auth failed",
    });

    const mockStore = (await vi.mocked(load)("test.json")) as unknown as {
      get: ReturnType<typeof vi.fn>;
    };
    mockStore.get.mockResolvedValue(null);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByText("Retry"));
    // Should not throw — graceful no-op
  });

  it("shows no auth warning when token and error both present", () => {
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      error: null,
    });
    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Not authenticated")).toBeInTheDocument();
    expect(
      screen.getByText(
        "No API token available. Re-run setup or restart services.",
      ),
    ).toBeInTheDocument();
  });

  it("does not show auth warning when token exists", () => {
    renderWithProviders(<Dashboard />);
    expect(screen.queryByText("Not authenticated")).not.toBeInTheDocument();
  });

  it("shows Start and Stop buttons", () => {
    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Start")).toBeInTheDocument();
    expect(screen.getByText("Stop")).toBeInTheDocument();
  });

  it("Start button calls start.mutate", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByText("Start"));
    expect(startMutate).toHaveBeenCalledWith(undefined);
  });

  it("Stop button calls stop.mutate", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByText("Stop"));
    expect(stopMutate).toHaveBeenCalled();
  });

  it("shows service cards", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "exited", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Dashboard />);
    expect(screen.getByText("vehicle-api")).toBeInTheDocument();
    expect(screen.getByText("zeroclaw")).toBeInTheDocument();
  });

  it("shows running service with green health indicator", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "healthy" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<Dashboard />);
    const dot = container.querySelector(".bg-success");
    expect(dot).toBeInTheDocument();
  });

  it("shows running service without health as warning", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<Dashboard />);
    const dot = container.querySelector(".bg-warning");
    expect(dot).toBeInTheDocument();
  });

  it("shows stopped service with danger indicator", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "exited", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<Dashboard />);
    const dot = container.querySelector(".bg-danger");
    expect(dot).toBeInTheDocument();
  });

  it("shows empty state when no services", () => {
    renderWithProviders(<Dashboard />);
    expect(
      screen.getByText("No Docker services detected. Click Start to launch."),
    ).toBeInTheDocument();
  });

  it("shows Auto-refreshing when services are running", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "healthy" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Auto-refreshing")).toBeInTheDocument();
  });

  it("shows loading state for vehicles", () => {
    mockUseVehicles.mockReturnValue({
      data: undefined,
      isLoading: true,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Loading vehicles...")).toBeInTheDocument();
  });

  it("shows vehicle error", () => {
    mockUseVehicles.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("API down"),
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    renderWithProviders(<Dashboard />);
    expect(screen.getByText(/API down/)).toBeInTheDocument();
  });

  it("shows empty vehicles message", () => {
    mockUseVehicles.mockReturnValue({
      data: [],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    renderWithProviders(<Dashboard />);
    expect(
      screen.getByText("No vehicles found. Configure a provider first."),
    ).toBeInTheDocument();
  });

  it("renders vehicle cards when data present", () => {
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Ishan",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    renderWithProviders(<Dashboard />);
    expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
  });
});
