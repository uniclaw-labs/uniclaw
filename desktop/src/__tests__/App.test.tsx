import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import App from "../App";
import { useAuthStore } from "../stores/authStore";
import { mockStore } from "./setup";
import { invoke } from "@tauri-apps/api/core";

// Mock useSetupCheck to control setup state
vi.mock("../hooks/useSetupCheck", () => ({
  useSetupCheck: vi.fn(),
}));

// Mock heavy child components to simplify rendering
vi.mock("../pages/Dashboard", () => ({
  default: () => <div data-testid="dashboard">Dashboard</div>,
}));
vi.mock("../pages/VehicleDetail", () => ({
  default: () => <div>VehicleDetail</div>,
}));
vi.mock("../pages/Services", () => ({
  default: () => <div>Services</div>,
}));
vi.mock("../pages/Logs", () => ({
  default: () => <div>Logs</div>,
}));
vi.mock("../pages/Settings", () => ({
  default: () => <div>Settings</div>,
}));
vi.mock("../pages/SetupWizard", () => ({
  default: () => <div data-testid="setup-wizard">SetupWizard</div>,
}));
vi.mock("../components/Sidebar", () => ({
  default: () => <div data-testid="sidebar">Sidebar</div>,
}));
vi.mock("../components/StatusBar", () => ({
  default: () => <div data-testid="statusbar">StatusBar</div>,
}));

import * as setupCheckHook from "../hooks/useSetupCheck";
const mockUseSetupCheck = vi.mocked(setupCheckHook.useSetupCheck);

function renderApp(initialRoute = "/") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("App", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: null,
    });
  });

  it("shows loading spinner while setup check is loading", () => {
    mockUseSetupCheck.mockReturnValue({
      data: undefined,
      isLoading: true,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    renderApp();
    expect(document.querySelector(".animate-spin")).toBeInTheDocument();
  });

  it("redirects to setup when setup is not complete", () => {
    mockUseSetupCheck.mockReturnValue({
      data: false,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    renderApp();
    expect(screen.getByTestId("setup-wizard")).toBeInTheDocument();
  });

  it("shows dashboard when setup is complete and has token", () => {
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });

    renderApp();
    expect(screen.getByTestId("dashboard")).toBeInTheDocument();
  });

  it("auto-authenticates using stored credentials when setup complete but no token", async () => {
    const mockAuthenticate = vi.fn();
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: null,
      authenticate: mockAuthenticate,
    });

    mockStore.get.mockImplementation(async (key: string) => {
      if (key === "oauth_client_id") return "desktop";
      if (key === "oauth_client_secret") return "secret123";
      return null;
    });

    // decrypt_store_value returns the plaintext secret
    vi.mocked(invoke).mockResolvedValueOnce("secret123");

    renderApp();

    await waitFor(() => {
      expect(mockAuthenticate).toHaveBeenCalledWith("desktop", "secret123");
    });
  });

  it("does not auto-authenticate if already has token", () => {
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    const mockAuthenticate = vi.fn();
    useAuthStore.setState({
      token: "existing-token",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
      authenticate: mockAuthenticate,
    });

    renderApp();
    expect(mockAuthenticate).not.toHaveBeenCalled();
  });

  it("does not retry auto-auth on error", () => {
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    const mockAuthenticate = vi.fn();
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: "Previous auth failed",
      authenticate: mockAuthenticate,
    });

    renderApp();
    expect(mockAuthenticate).not.toHaveBeenCalled();
  });

  it("shows authenticating spinner while loading auth", () => {
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: true,
      error: null,
    });

    renderApp();
    expect(screen.getByText("Authenticating...")).toBeInTheDocument();
  });

  it("renders setup wizard at /setup route", () => {
    mockUseSetupCheck.mockReturnValue({
      data: false,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    renderApp("/setup");
    expect(screen.getByTestId("setup-wizard")).toBeInTheDocument();
  });

  it("redirects unknown routes to /", () => {
    mockUseSetupCheck.mockReturnValue({
      data: true,
      isLoading: false,
    } as unknown as ReturnType<typeof setupCheckHook.useSetupCheck>);

    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });

    renderApp("/nonexistent");
    expect(screen.getByTestId("dashboard")).toBeInTheDocument();
  });
});
