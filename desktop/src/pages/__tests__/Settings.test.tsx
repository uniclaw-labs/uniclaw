import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { invoke } from "@tauri-apps/api/core";
import { renderWithProviders } from "../../__tests__/test-utils";
import Settings from "../Settings";
import { useSettingsStore } from "../../stores/settingsStore";

const mockInvoke = vi.mocked(invoke);

describe("Settings", () => {
  beforeEach(() => {
    mockInvoke.mockReset();
    mockInvoke.mockResolvedValue("/opt/uniclaw");
    useSettingsStore.setState({
      pollInterval: 30_000,
      autoStartDocker: false,
      composePath: "",
    });
  });

  it("renders heading", () => {
    renderWithProviders(<Settings />);
    expect(screen.getByText("Settings")).toBeInTheDocument();
  });

  it("shows polling interval select", () => {
    renderWithProviders(<Settings />);
    expect(screen.getByText("Polling interval")).toBeInTheDocument();
    const select = screen.getByDisplayValue("30 seconds");
    expect(select).toBeInTheDocument();
  });

  it("updates poll interval on change", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Settings />);
    const select = screen.getByDisplayValue("30 seconds");
    await user.selectOptions(select, "60000");
    expect(useSettingsStore.getState().pollInterval).toBe(60_000);
  });

  it("shows auto-start toggle", () => {
    renderWithProviders(<Settings />);
    expect(screen.getByText("Auto-start Docker")).toBeInTheDocument();
  });

  it("toggles auto-start docker", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Settings />);
    // Find the toggle button (it's not a checkbox, it's a styled button)
    const toggle = screen.getByText("Auto-start Docker").closest("div")?.parentElement?.querySelector("button");
    expect(toggle).toBeTruthy();
    await user.click(toggle!);
    expect(useSettingsStore.getState().autoStartDocker).toBe(true);
  });

  it("shows compose path", () => {
    renderWithProviders(<Settings />);
    expect(screen.getByText("Compose path")).toBeInTheDocument();
  });
});
