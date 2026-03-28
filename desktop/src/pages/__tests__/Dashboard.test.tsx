import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import Dashboard from "../Dashboard";
import { useAuthStore } from "../../stores/authStore";
import * as vehicleHook from "../../hooks/useVehicles";
import * as vehiclesApi from "../../api/vehicles";
import { load } from "@tauri-apps/plugin-store";
import { invoke } from "@tauri-apps/api/core";
import * as router from "react-router-dom";

vi.mock("react-router-dom", async (importOriginal) => {
  const orig = await importOriginal<typeof router>();
  return { ...orig, useNavigate: vi.fn() };
});

vi.mock("../../hooks/useVehicles", () => ({
  useVehicles: vi.fn(),
}));

vi.mock("../../api/vehicles", async (importOriginal) => {
  const orig = await importOriginal<typeof vehiclesApi>();
  return { ...orig, deleteVehicle: vi.fn() };
});

const mockDeleteVehicle = vi.mocked(vehiclesApi.deleteVehicle);

const mockUseVehicles = vi.mocked(vehicleHook.useVehicles);

function setupDefaults() {
  mockUseVehicles.mockReturnValue({
    data: undefined,
    isLoading: false,
    error: null,
  } as unknown as ReturnType<typeof vehicleHook.useVehicles>);
}

describe("Dashboard", () => {
  beforeEach(() => {
    setupDefaults();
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
    // decrypt_store_value returns the plaintext secret
    vi.mocked(invoke).mockResolvedValueOnce("secret123");
    await user.click(screen.getByText("Retry"));

    await waitFor(() => {
      expect(mockAuthenticate).toHaveBeenCalledWith("desktop", "secret123");
    });
  });

  it("does not show auth warning when token exists", () => {
    renderWithProviders(<Dashboard />);
    expect(screen.queryByText("Not authenticated")).not.toBeInTheDocument();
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

  it("shows empty vehicles message with add vehicle prompt", () => {
    mockUseVehicles.mockReturnValue({
      data: [],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    renderWithProviders(<Dashboard />);
    expect(
      screen.getByText(/No vehicles found.*Add Vehicle/),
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

  it("shows Add Vehicle button", () => {
    renderWithProviders(<Dashboard />);
    expect(screen.getByText("Add Vehicle")).toBeInTheDocument();
  });

  it("navigates to setup when Add Vehicle is clicked", async () => {
    const mockNavigate = vi.fn();
    vi.mocked(router.useNavigate).mockReturnValue(mockNavigate);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByText("Add Vehicle"));

    expect(mockNavigate).toHaveBeenCalledWith("/setup");
  });

  it("shows delete button on vehicle cards", () => {
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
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
    expect(screen.getByLabelText("Delete Test Car")).toBeInTheDocument();
  });

  it("shows confirmation dialog when delete is clicked", async () => {
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByLabelText("Delete Test Car"));
    expect(screen.getByText("Delete Vehicle")).toBeInTheDocument();
    expect(screen.getByText("Cancel")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("cancel button dismisses delete dialog", async () => {
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByLabelText("Delete Test Car"));
    await user.click(screen.getByText("Cancel"));
    expect(screen.queryByText("Delete Vehicle")).not.toBeInTheDocument();
  });


  it("calls deleteVehicle API when delete is confirmed", async () => {
    mockDeleteVehicle.mockResolvedValue({ status: "ok", message: "Vehicle removed" });
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByLabelText("Delete Test Car"));
    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(mockDeleteVehicle).toHaveBeenCalledWith("tok", "v1");
    });
  });

  it("shows error message when delete fails", async () => {
    mockDeleteVehicle.mockRejectedValue(new Error("Server error: 500"));
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByLabelText("Delete Test Car"));
    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(screen.getByText(/Server error: 500/)).toBeInTheDocument();
    });
    // Dialog stays open on error
    expect(screen.getByText("Delete Vehicle")).toBeInTheDocument();
  });

  it("clears delete error when cancel is clicked after error", async () => {
    mockDeleteVehicle.mockRejectedValue(new Error("Network error"));
    mockUseVehicles.mockReturnValue({
      data: [
        {
          id: "v1",
          name: "Test Car",
          model: "EV9",
          year: "2025",
          provider: "kia",
          status: null,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof vehicleHook.useVehicles>);

    const user = userEvent.setup();
    renderWithProviders(<Dashboard />);
    await user.click(screen.getByLabelText("Delete Test Car"));
    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(screen.getByText(/Network error/)).toBeInTheDocument();
    });

    await user.click(screen.getByText("Cancel"));
    expect(screen.queryByText("Delete Vehicle")).not.toBeInTheDocument();
    expect(screen.queryByText(/Network error/)).not.toBeInTheDocument();
  });
});
