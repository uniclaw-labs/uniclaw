import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import CommandButton from "../CommandButton";
import { useAuthStore } from "../../stores/authStore";
import { Lock } from "lucide-react";
import * as vehicles from "../../api/vehicles";

vi.mock("../../api/vehicles", () => ({
  sendVehicleCommand: vi.fn(),
}));

const mockSend = vi.mocked(vehicles.sendVehicleCommand);

describe("CommandButton", () => {
  beforeEach(() => {
    mockSend.mockReset();
    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 60_000,
      loading: false,
      error: null,
    });
  });

  it("renders label and icon", () => {
    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );
    expect(screen.getByText("Lock")).toBeInTheDocument();
  });

  it("sends command on click", async () => {
    mockSend.mockResolvedValue({ status: "ok", message: "Locked" });
    const user = userEvent.setup();

    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );

    await user.click(screen.getByRole("button"));
    expect(mockSend).toHaveBeenCalledWith("test-token", "v1", "lock");
  });

  it("shows success feedback", async () => {
    mockSend.mockResolvedValue({ status: "ok", message: "Locked successfully" });
    const user = userEvent.setup();

    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );

    await user.click(screen.getByRole("button"));
    await waitFor(() => {
      expect(screen.getByText("Locked successfully")).toBeInTheDocument();
    });
  });

  it("shows error feedback", async () => {
    mockSend.mockRejectedValue(new Error("timeout"));
    const user = userEvent.setup();

    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );

    await user.click(screen.getByRole("button"));
    await waitFor(() => {
      expect(screen.getByText(/timeout/)).toBeInTheDocument();
    });
  });

  it("disables button when no token", () => {
    useAuthStore.setState({ token: null, expiresAt: null });
    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );
    expect(screen.getByRole("button")).toBeDisabled();
  });

  it("shows Sending... while pending", async () => {
    mockSend.mockImplementation(() => new Promise(() => {})); // never resolves
    const user = userEvent.setup();

    renderWithProviders(
      <CommandButton vehicleId="v1" command="lock" label="Lock" icon={Lock} />,
    );

    await user.click(screen.getByRole("button"));
    await waitFor(() => {
      expect(screen.getByText("Sending...")).toBeInTheDocument();
    });
  });

  it("renders danger variant styling", () => {
    const { container } = renderWithProviders(
      <CommandButton
        vehicleId="v1"
        command="unlock"
        label="Unlock"
        icon={Lock}
        variant="danger"
      />,
    );
    const button = screen.getByRole("button");
    expect(button.className).toContain("border-red-700");
    expect(button.className).toContain("text-red-400");
    expect(container).toBeTruthy();
  });
});
