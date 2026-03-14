import { describe, it, expect, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import LogViewer from "../LogViewer";
import * as dockerHook from "../../hooks/useDocker";

vi.mock("../../hooks/useDocker", () => ({
  useDockerLogs: vi.fn(),
}));

const mockUseDockerLogs = vi.mocked(dockerHook.useDockerLogs);

describe("LogViewer", () => {
  it("renders refresh button", () => {
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    renderWithProviders(<LogViewer />);
    expect(screen.getByText("Refresh")).toBeInTheDocument();
  });

  it("shows placeholder text when no data", () => {
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    renderWithProviders(<LogViewer />);
    expect(screen.getByText("Click Refresh to load logs.")).toBeInTheDocument();
  });

  it("shows log data when available", () => {
    mockUseDockerLogs.mockReturnValue({
      data: "2024-01-01 INFO: Server started",
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    renderWithProviders(<LogViewer />);
    expect(screen.getByText("2024-01-01 INFO: Server started")).toBeInTheDocument();
  });

  it("shows Loading... when fetching", () => {
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: true,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    renderWithProviders(<LogViewer />);
    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  it("has line count selector with options", () => {
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    renderWithProviders(<LogViewer />);
    const select = screen.getByRole("combobox");
    expect(select).toBeInTheDocument();
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(4);
    expect(options.map((o) => o.textContent)).toEqual([
      "50 lines",
      "200 lines",
      "500 lines",
      "1000 lines",
    ]);
  });

  it("calls refetch when refresh clicked", async () => {
    const refetch = vi.fn();
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch,
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    const user = userEvent.setup();
    renderWithProviders(<LogViewer />);
    await user.click(screen.getByText("Refresh"));
    expect(refetch).toHaveBeenCalled();
  });

  it("changes line count when select value changes", async () => {
    mockUseDockerLogs.mockReturnValue({
      data: undefined,
      refetch: vi.fn(),
      isFetching: false,
    } as unknown as ReturnType<typeof dockerHook.useDockerLogs>);

    const user = userEvent.setup();
    renderWithProviders(<LogViewer />);

    const select = screen.getByRole("combobox");
    await user.selectOptions(select, "500");
    expect(select).toHaveValue("500");
  });
});
