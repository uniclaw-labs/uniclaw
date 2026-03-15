import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import Services from "../Services";
import * as dockerHook from "../../hooks/useDocker";
import * as dockerApi from "../../api/docker";

vi.mock("../../hooks/useDocker", () => ({
  useDockerStatus: vi.fn(),
  useDockerStart: vi.fn(),
  useDockerStop: vi.fn(),
}));

vi.mock("../../api/docker", async (importOriginal) => {
  const orig = await importOriginal<typeof dockerApi>();
  return {
    ...orig,
    getComposePath: vi.fn(),
    setProjectDir: vi.fn(),
  };
});

const mockUseDockerStatus = vi.mocked(dockerHook.useDockerStatus);
const mockUseDockerStart = vi.mocked(dockerHook.useDockerStart);
const mockUseDockerStop = vi.mocked(dockerHook.useDockerStop);
const mockGetComposePath = vi.mocked(dockerApi.getComposePath);
const mockSetProjectDir = vi.mocked(dockerApi.setProjectDir);

const mockStartMutate = vi.fn();
const mockStopMutate = vi.fn();
const mockRefetch = vi.fn();

function setupDefaults() {
  mockUseDockerStatus.mockReturnValue({
    data: { services: [], compose_available: true },
    isLoading: false,
    error: null,
    isFetching: false,
    refetch: mockRefetch,
  } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

  mockUseDockerStart.mockReturnValue({
    mutate: mockStartMutate,
    isPending: false,
  } as unknown as ReturnType<typeof dockerHook.useDockerStart>);

  mockUseDockerStop.mockReturnValue({
    mutate: mockStopMutate,
    isPending: false,
  } as unknown as ReturnType<typeof dockerHook.useDockerStop>);
}

describe("Services", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setupDefaults();
  });

  it("renders title and action buttons", () => {
    renderWithProviders(<Services />);
    expect(screen.getByText("Services")).toBeInTheDocument();
    expect(screen.getByText("Start All")).toBeInTheDocument();
    expect(screen.getByText("Stop All")).toBeInTheDocument();
    expect(screen.getByText("Refresh")).toBeInTheDocument();
  });

  it("shows loading state", () => {
    mockUseDockerStatus.mockReturnValue({
      data: undefined,
      isLoading: true,
      error: null,
      isFetching: true,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(screen.getByText("Loading services...")).toBeInTheDocument();
  });

  it("shows services grid when data is present", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "running", health: "healthy" },
        ],
        compose_available: true,
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(screen.getByText("vehicle-api")).toBeInTheDocument();
    expect(screen.getByText("zeroclaw")).toBeInTheDocument();
  });

  it("shows healthy indicator for running+healthy services", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "api", status: "running", health: "healthy" },
        ],
        compose_available: true,
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    const dot = screen.getByText("api").previousElementSibling;
    expect(dot?.className).toContain("bg-success");
  });

  it("shows warning indicator for running but not healthy", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "ollama", status: "running", health: "unhealthy" },
        ],
        compose_available: true,
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    const dot = screen.getByText("ollama").previousElementSibling;
    expect(dot?.className).toContain("bg-warning");
  });

  it("shows danger indicator for stopped services", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "api", status: "exited", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    const dot = screen.getByText("api").previousElementSibling;
    expect(dot?.className).toContain("bg-danger");
  });

  it("shows empty state when no services detected", () => {
    renderWithProviders(<Services />);
    expect(
      screen.getByText("No Docker services detected. Click Start All to launch."),
    ).toBeInTheDocument();
  });

  it("calls start.mutate on Start All click", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Start All"));
    expect(mockStartMutate).toHaveBeenCalledWith(undefined);
  });

  it("calls stop.mutate on Stop All click", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Stop All"));
    expect(mockStopMutate).toHaveBeenCalled();
  });

  it("calls refetch on Refresh click", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Refresh"));
    expect(mockRefetch).toHaveBeenCalled();
  });

  // Error display tests

  it("shows query error with error banner", () => {
    mockUseDockerStatus.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("invoke failed"),
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(screen.getByText("Failed to load services")).toBeInTheDocument();
    expect(screen.getByText(/invoke failed/)).toBeInTheDocument();
  });

  it("shows backend error from docker compose failure", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "no configuration file provided: not found",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(screen.getByText("Failed to load services")).toBeInTheDocument();
    expect(screen.getByText("no configuration file provided: not found")).toBeInTheDocument();
  });

  it("does not show empty state when there is an error", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "docker compose ps failed",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(
      screen.queryByText("No Docker services detected. Click Start All to launch."),
    ).not.toBeInTheDocument();
  });

  it("shows 'Set project directory' link in error banner", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "docker compose ps failed",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<Services />);
    expect(screen.getByText("Set project directory")).toBeInTheDocument();
  });

  // Project directory configuration tests

  it("opens dir config panel and shows current path", async () => {
    mockGetComposePath.mockResolvedValue("/Users/test/uniclaw");
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "not found",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Set project directory"));

    await waitFor(() => {
      expect(screen.getByText("Project Directory")).toBeInTheDocument();
      expect(screen.getByText("Current: /Users/test/uniclaw")).toBeInTheDocument();
    });
  });

  it("saves project directory and refetches on Save", async () => {
    mockGetComposePath.mockResolvedValue("/old/path");
    mockSetProjectDir.mockResolvedValue(undefined);
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "not found",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Set project directory"));

    await waitFor(() => {
      expect(screen.getByText("Project Directory")).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText("/path/to/uniclaw");
    await user.clear(input);
    await user.type(input, "/Users/test/uniclaw");
    await user.click(screen.getByText("Save"));

    await waitFor(() => {
      expect(mockSetProjectDir).toHaveBeenCalledWith("/Users/test/uniclaw");
      expect(mockRefetch).toHaveBeenCalled();
    });
  });

  it("shows error when set_project_dir fails", async () => {
    mockGetComposePath.mockResolvedValue("/old/path");
    mockSetProjectDir.mockRejectedValue("No docker-compose.yml found in /bad/path");
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "not found",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Set project directory"));

    await waitFor(() => {
      expect(screen.getByText("Project Directory")).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText("/path/to/uniclaw");
    await user.clear(input);
    await user.type(input, "/bad/path");
    await user.click(screen.getByText("Save"));

    await waitFor(() => {
      expect(screen.getByText(/No docker-compose.yml found/)).toBeInTheDocument();
    });
  });

  it("cancel button closes dir config panel", async () => {
    mockGetComposePath.mockResolvedValue("/some/path");
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [],
        compose_available: true,
        error: "not found",
      },
      isLoading: false,
      error: null,
      isFetching: false,
      refetch: mockRefetch,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const user = userEvent.setup();
    renderWithProviders(<Services />);
    await user.click(screen.getByText("Set project directory"));

    await waitFor(() => {
      expect(screen.getByText("Project Directory")).toBeInTheDocument();
    });

    await user.click(screen.getByText("Cancel"));
    expect(screen.queryByText("Project Directory")).not.toBeInTheDocument();
  });
});
