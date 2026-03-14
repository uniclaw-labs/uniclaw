import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import Providers from "../Providers";
import * as providerHook from "../../hooks/useProviders";
import { invoke } from "@tauri-apps/api/core";

vi.mock("../../hooks/useProviders", () => ({
  useProviders: vi.fn(),
}));

const mockUseProviders = vi.mocked(providerHook.useProviders);
const mockInvoke = vi.mocked(invoke);

describe("Providers", () => {
  beforeEach(() => {
    mockUseProviders.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);
    mockInvoke.mockReset();
  });

  it("renders heading", () => {
    renderWithProviders(<Providers />);
    expect(screen.getByText("Providers")).toBeInTheDocument();
  });

  it("shows Add Provider button", () => {
    renderWithProviders(<Providers />);
    expect(screen.getByText("Add Provider")).toBeInTheDocument();
  });

  it("shows loading state", () => {
    mockUseProviders.mockReturnValue({
      data: undefined,
      isLoading: true,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText("Loading...")).toBeInTheDocument();
  });

  it("shows error state", () => {
    mockUseProviders.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("Network error"),
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText(/Network error/)).toBeInTheDocument();
  });

  it("shows empty state", () => {
    mockUseProviders.mockReturnValue({
      data: [],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText(/No providers configured/)).toBeInTheDocument();
  });

  it("renders provider cards", () => {
    mockUseProviders.mockReturnValue({
      data: [
        {
          id: "p1",
          type: "kia",
          authenticated: true,
          otp_pending: false,
          vehicle_count: 2,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText("kia")).toBeInTheDocument();
    expect(screen.getByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("2 vehicles")).toBeInTheDocument();
  });

  it("shows OTP pending badge", () => {
    mockUseProviders.mockReturnValue({
      data: [
        {
          id: "p1",
          type: "kia",
          authenticated: false,
          otp_pending: true,
          vehicle_count: 0,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText("OTP pending")).toBeInTheDocument();
  });

  it("opens add provider panel on click", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    expect(screen.getByText("Select Provider")).toBeInTheDocument();
  });

  it("shows singular vehicle text", () => {
    mockUseProviders.mockReturnValue({
      data: [
        {
          id: "p1",
          type: "kia",
          authenticated: true,
          otp_pending: false,
          vehicle_count: 1,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText("1 vehicle")).toBeInTheDocument();
  });

  it("shows Not connected for unauthenticated provider", () => {
    mockUseProviders.mockReturnValue({
      data: [
        {
          id: "p1",
          type: "kia",
          authenticated: false,
          otp_pending: false,
          vehicle_count: 0,
        },
      ],
      isLoading: false,
      error: null,
    } as unknown as ReturnType<typeof providerHook.useProviders>);

    renderWithProviders(<Providers />);
    expect(screen.getByText("Not connected")).toBeInTheDocument();
  });

  it("hides Add Provider button when panel is open", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    // The Add Provider button should be hidden when adding
    expect(screen.queryByText("Add Provider")).not.toBeInTheDocument();
  });

  it("selects a provider and shows credential form", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));

    // Click Kia Connect in the provider list
    await user.click(screen.getByText("Kia Connect"));

    // Should now show credential form with title
    expect(screen.getByText("Kia Connect Credentials")).toBeInTheDocument();
    expect(screen.getByText("Email")).toBeInTheDocument();
    expect(screen.getByText("Password")).toBeInTheDocument();
  });

  it("close button resets adding state", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    expect(screen.getByText("Select Provider")).toBeInTheDocument();

    // Click the X close button
    const closeButtons = screen.getAllByRole("button");
    const closeBtn = closeButtons.find(
      (btn) => btn.querySelector("svg") && btn.textContent === "",
    );
    expect(closeBtn).toBeTruthy();
    await user.click(closeBtn!);

    // Should return to normal state
    expect(screen.getByText("Add Provider")).toBeInTheDocument();
  });

  it("back button in credential form returns to provider list", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    expect(screen.getByText("Kia Connect Credentials")).toBeInTheDocument();

    await user.click(screen.getByText("Back"));

    expect(screen.getByText("Select Provider")).toBeInTheDocument();
  });

  it("handleSave calls invoke and shows success", async () => {
    mockInvoke.mockResolvedValue(undefined);
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    await user.click(screen.getByText("Save Credentials"));

    await waitFor(() => {
      expect(mockInvoke).toHaveBeenCalledWith("write_env_file", {
        entries: expect.any(Object),
      });
    });

    await waitFor(() => {
      expect(
        screen.getByText("Saved! Restart services to apply."),
      ).toBeInTheDocument();
    });
  });

  it("resets adding state after save success timeout", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mockInvoke.mockResolvedValue(undefined);
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    await user.click(screen.getByText("Save Credentials"));

    await waitFor(() => {
      expect(
        screen.getByText("Saved! Restart services to apply."),
      ).toBeInTheDocument();
    });

    // Advance past the 1500ms setTimeout
    await act(async () => {
      vi.advanceTimersByTime(1600);
    });

    // After timeout, should reset to showing Add Provider button
    await waitFor(() => {
      expect(screen.getByText("Add Provider")).toBeInTheDocument();
    });

    vi.useRealTimers();
  });

  it("handleSave shows error on invoke failure", async () => {
    mockInvoke.mockRejectedValue(new Error("Write failed"));
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    await user.click(screen.getByText("Save Credentials"));

    await waitFor(() => {
      expect(screen.getByText(/Write failed/)).toBeInTheDocument();
    });
  });

  it("shows Saving... while saving", async () => {
    mockInvoke.mockImplementation(() => new Promise(() => {})); // never resolves
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    await user.click(screen.getByText("Save Credentials"));

    await waitFor(() => {
      expect(screen.getByText("Saving...")).toBeInTheDocument();
    });
  });

  it("filters out demo provider from add panel", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));

    // Demo should not appear as a selectable provider
    expect(screen.queryByText("Demo Mode")).not.toBeInTheDocument();
  });

  it("applies default values when selecting provider", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));

    // Select Hyundai/Genesis which has a brand default
    await user.click(screen.getByText("Hyundai / Genesis"));

    // Should show the credential form with fields
    expect(screen.getByText("Hyundai / Genesis Credentials")).toBeInTheDocument();
  });

  it("typing in credential fields updates form values", async () => {
    const user = userEvent.setup();
    renderWithProviders(<Providers />);
    await user.click(screen.getByText("Add Provider"));
    await user.click(screen.getByText("Kia Connect"));

    const emailInput = screen.getByRole("textbox");
    await user.type(emailInput, "test@example.com");
    expect(emailInput).toHaveValue("test@example.com");
  });
});
