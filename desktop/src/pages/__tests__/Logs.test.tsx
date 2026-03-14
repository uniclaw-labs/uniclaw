import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import Logs from "../Logs";
import * as dockerHook from "../../hooks/useDocker";

vi.mock("../../hooks/useDocker", () => ({
  useDockerStatus: vi.fn(),
  useDockerLogs: vi.fn(),
}));

const mockUseDockerStatus = vi.mocked(dockerHook.useDockerStatus);
const mockUseDockerLogs = vi.mocked(dockerHook.useDockerLogs);

describe("Logs", () => {
  beforeEach(() => {
    mockUseDockerStatus.mockReturnValue({
      data: {
        services: [
          { name: "vehicle-api", status: "running", health: "healthy" },
          { name: "zeroclaw", status: "running", health: "" },
        ],
        compose_available: true,
      },
      isLoading: false,
    } as ReturnType<typeof dockerHook.useDockerStatus>);

    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);
  });

  it("renders heading", () => {
    renderWithProviders(<Logs />);
    expect(screen.getByText("Logs")).toBeInTheDocument();
  });

  it("shows service selector with All services option", () => {
    renderWithProviders(<Logs />);
    expect(screen.getByText("All services")).toBeInTheDocument();
  });

  it("shows service names in selector", () => {
    renderWithProviders(<Logs />);
    expect(screen.getByText("vehicle-api")).toBeInTheDocument();
    expect(screen.getByText("zeroclaw")).toBeInTheDocument();
  });

  it("renders LogViewer component", () => {
    renderWithProviders(<Logs />);
    expect(screen.getByText("Refresh")).toBeInTheDocument();
  });

  it("changes selected service when select value changes", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Logs />);

    const selects = screen.getAllByRole("combobox");
    // The first combobox is the service selector
    const serviceSelect = selects[0];
    await user.selectOptions(serviceSelect, "vehicle-api");
    expect(serviceSelect).toHaveValue("vehicle-api");
  });

  it("clears selected service when All services chosen", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Logs />);

    const selects = screen.getAllByRole("combobox");
    const serviceSelect = selects[0];

    // Select a service first
    await user.selectOptions(serviceSelect, "vehicle-api");
    expect(serviceSelect).toHaveValue("vehicle-api");

    // Then switch back to All services (empty value)
    await user.selectOptions(serviceSelect, "");
    expect(serviceSelect).toHaveValue("");
  });
});
