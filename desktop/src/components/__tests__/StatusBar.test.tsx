import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "../../__tests__/test-utils";
import StatusBar from "../StatusBar";
import * as dockerHook from "../../hooks/useDocker";

vi.mock("../../hooks/useDocker", () => ({
  useDockerStatus: vi.fn(),
}));

const mockUseDockerStatus = vi.mocked(dockerHook.useDockerStatus);

describe("StatusBar", () => {
  it("shows loading text when loading", () => {
    mockUseDockerStatus.mockReturnValue({
      data: undefined,
      isLoading: true,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<StatusBar />);
    expect(screen.getByText("Checking services...")).toBeInTheDocument();
  });

  it("shows no services when empty", () => {
    mockUseDockerStatus.mockReturnValue({
      data: { services: [], compose_available: true },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<StatusBar />);
    expect(screen.getByText("No services detected")).toBeInTheDocument();
  });

  it("shows running/total count", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "api", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "exited", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<StatusBar />);
    expect(screen.getByText("1/2 services running")).toBeInTheDocument();
  });

  it("shows all running when all services are up", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "api", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "running", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    renderWithProviders(<StatusBar />);
    expect(screen.getByText("2/2 services running")).toBeInTheDocument();
  });

  it("uses green dot when all running", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [{ name: "api", status: "running", health: "healthy" }],
        compose_available: true,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<StatusBar />);
    expect(container.querySelector(".bg-success")).toBeInTheDocument();
  });

  it("uses yellow dot when partially running", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "api", status: "running", health: "" },
          { name: "z", status: "exited", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<StatusBar />);
    expect(container.querySelector(".bg-warning")).toBeInTheDocument();
  });

  it("uses red dot when none running", () => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [{ name: "api", status: "exited", health: "" }],
        compose_available: true,
      },
      isLoading: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerStatus>);

    const { container } = renderWithProviders(<StatusBar />);
    expect(container.querySelector(".bg-danger")).toBeInTheDocument();
  });
});
