import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "../../__tests__/test-utils";
import Sidebar from "../Sidebar";

describe("Sidebar", () => {
  it("renders app name", () => {
    renderWithProviders(<Sidebar />);
    expect(screen.getByText("UniClaw")).toBeInTheDocument();
  });

  it("renders all nav links", () => {
    renderWithProviders(<Sidebar />);
    expect(screen.getByText("Dashboard")).toBeInTheDocument();
    expect(screen.getByText("Providers")).toBeInTheDocument();
    expect(screen.getByText("Logs")).toBeInTheDocument();
    expect(screen.getByText("Settings")).toBeInTheDocument();
  });

  it("renders correct link destinations", () => {
    renderWithProviders(<Sidebar />);
    const dashboard = screen.getByText("Dashboard").closest("a");
    expect(dashboard?.getAttribute("href")).toBe("/");
    const providers = screen.getByText("Providers").closest("a");
    expect(providers?.getAttribute("href")).toBe("/providers");
    const logs = screen.getByText("Logs").closest("a");
    expect(logs?.getAttribute("href")).toBe("/logs");
    const settings = screen.getByText("Settings").closest("a");
    expect(settings?.getAttribute("href")).toBe("/settings");
  });

  it("shows version number", () => {
    renderWithProviders(<Sidebar />);
    expect(screen.getByText("v0.2.0")).toBeInTheDocument();
  });
});
