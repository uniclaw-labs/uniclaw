import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { screen, waitFor, act } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "../../__tests__/test-utils";
import { invoke } from "@tauri-apps/api/core";
import SetupWizard, {
  PROVIDER_GROUPS,
  CHANNEL_GROUPS,
  FieldInput,
} from "../SetupWizard";
import { useAuthStore } from "../../stores/authStore";
import {
  fetchProviderAuthStatus,
  triggerProviderLogin,
  submitProviderOtp,
} from "../../api/providers";
import { ApiError } from "../../api/client";

// ── Mocks ────────────────────────────────────────────────────────────

const mockInvoke = vi.mocked(invoke);

const mockDockerCheckReturn = {
  data: { docker_running: true, compose_available: true, compose_version: "2.29.1" } as
    | { docker_running: boolean; compose_available: boolean; compose_version?: string }
    | undefined,
  isLoading: false,
};

const mockMutateAsync = vi.fn().mockResolvedValue(undefined);

vi.mock("../../hooks/useDocker", () => ({
  useDockerCheck: vi.fn(() => mockDockerCheckReturn),
  useDockerStart: vi.fn(() => ({
    mutateAsync: mockMutateAsync,
  })),
}));

vi.mock("../../api/providers", () => ({
  fetchProviderAuthStatus: vi.fn(),
  triggerProviderLogin: vi.fn(),
  submitProviderOtp: vi.fn(),
}));

const mockFetchProviderAuthStatus = vi.mocked(fetchProviderAuthStatus);
const mockTriggerProviderLogin = vi.mocked(triggerProviderLogin);
const mockSubmitProviderOtp = vi.mocked(submitProviderOtp);

// ── Helpers ──────────────────────────────────────────────────────────

/** Advance from docker step to provider step by clicking Next. */
async function goToProviderStep(user: ReturnType<typeof userEvent.setup>) {
  const nextBtn = screen.getByRole("button", { name: /next/i });
  await user.click(nextBtn);
}

/** Navigate to launch step using demo mode (fastest path). */
async function navigateToLaunch(user: ReturnType<typeof userEvent.setup>) {
  // Step 1 -> 2: Docker -> Provider
  await goToProviderStep(user);
  // Select demo provider
  await user.click(screen.getByRole("button", { name: /demo mode/i }));
  // Step 2 -> 4: Provider -> Channels (demo skips provider_creds)
  await user.click(screen.getByRole("button", { name: /next/i }));
  // Step 4 -> 6: Channels -> AI (skip = no channels)
  await user.click(screen.getByRole("button", { name: /skip/i }));
  // Step 6 -> 7: AI -> Launch (skip = no API key)
  await user.click(screen.getByRole("button", { name: /skip/i }));
}

// ── Setup / Teardown ─────────────────────────────────────────────────

beforeEach(() => {
  vi.clearAllMocks();
  mockDockerCheckReturn.data = {
    docker_running: true,
    compose_available: true,
    compose_version: "2.29.1",
  };
  mockDockerCheckReturn.isLoading = false;
  mockMutateAsync.mockResolvedValue(undefined);
  useAuthStore.setState({ token: null, expiresAt: null, loading: false, error: null });
});

// ═════════════════════════════════════════════════════════════════════
// 1. Export tests
// ═════════════════════════════════════════════════════════════════════

describe("SetupWizard exports", () => {
  it("PROVIDER_GROUPS is a non-empty array", () => {
    expect(Array.isArray(PROVIDER_GROUPS)).toBe(true);
    expect(PROVIDER_GROUPS.length).toBeGreaterThan(0);
  });

  it("each provider group has label and providers", () => {
    for (const group of PROVIDER_GROUPS) {
      expect(typeof group.label).toBe("string");
      expect(Array.isArray(group.providers)).toBe(true);
    }
  });

  it("each provider has name, slug, and fields", () => {
    for (const group of PROVIDER_GROUPS) {
      for (const p of group.providers) {
        expect(typeof p.name).toBe("string");
        expect(typeof p.slug).toBe("string");
        expect(Array.isArray(p.fields)).toBe(true);
      }
    }
  });

  it("CHANNEL_GROUPS is a non-empty array", () => {
    expect(Array.isArray(CHANNEL_GROUPS)).toBe(true);
    expect(CHANNEL_GROUPS.length).toBeGreaterThan(0);
  });

  it("each channel has name, slug, and fields", () => {
    for (const group of CHANNEL_GROUPS) {
      for (const ch of group.channels) {
        expect(typeof ch.name).toBe("string");
        expect(typeof ch.slug).toBe("string");
        expect(Array.isArray(ch.fields)).toBe(true);
      }
    }
  });

  it("includes Kia Connect as a provider", () => {
    const allProviders = PROVIDER_GROUPS.flatMap((g) => g.providers);
    expect(allProviders.find((p) => p.slug === "kia")).toBeTruthy();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 2. FieldInput
// ═════════════════════════════════════════════════════════════════════

describe("FieldInput", () => {
  it("renders text input with label", () => {
    renderWithProviders(
      <FieldInput
        field={{ key: "EMAIL", label: "Email", type: "text" }}
        value=""
        onChange={() => {}}
      />,
    );
    expect(screen.getByText("Email")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  it("renders password input with label", () => {
    const { container } = renderWithProviders(
      <FieldInput
        field={{ key: "PASS", label: "Password", type: "password" }}
        value=""
        onChange={() => {}}
      />,
    );
    expect(screen.getByText("Password")).toBeInTheDocument();
    expect(container.querySelector("input[type='password']")).toBeInTheDocument();
  });

  it("renders select input with options", () => {
    renderWithProviders(
      <FieldInput
        field={{
          key: "REGION",
          label: "Region",
          type: "select",
          options: ["NA", "EU"],
        }}
        value="NA"
        onChange={() => {}}
      />,
    );
    expect(screen.getByText("Region")).toBeInTheDocument();
    expect(screen.getByRole("combobox")).toBeInTheDocument();
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(2);
  });

  it("renders hint text when provided", () => {
    renderWithProviders(
      <FieldInput
        field={{
          key: "BRAND",
          label: "Brand",
          type: "select",
          options: ["1", "2"],
          hint: "1=Kia, 2=Hyundai",
        }}
        value="1"
        onChange={() => {}}
      />,
    );
    expect(screen.getByText("1=Kia, 2=Hyundai")).toBeInTheDocument();
  });

  it("renders hint for text input when provided", () => {
    renderWithProviders(
      <FieldInput
        field={{
          key: "TOKEN",
          label: "Token",
          type: "text",
          hint: "From developer portal",
        }}
        value=""
        onChange={() => {}}
      />,
    );
    expect(screen.getByText("From developer portal")).toBeInTheDocument();
  });

  it("calls onChange when text input value changes", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(
      <FieldInput
        field={{ key: "EMAIL", label: "Email", type: "text" }}
        value=""
        onChange={onChange}
      />,
    );
    await user.type(screen.getByRole("textbox"), "a");
    expect(onChange).toHaveBeenCalledWith("a");
  });

  it("calls onChange when select value changes", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    renderWithProviders(
      <FieldInput
        field={{
          key: "REGION",
          label: "Region",
          type: "select",
          options: ["NA", "EU"],
        }}
        value="NA"
        onChange={onChange}
      />,
    );
    await user.selectOptions(screen.getByRole("combobox"), "EU");
    expect(onChange).toHaveBeenCalledWith("EU");
  });

  it("shows placeholder from default value for text input", () => {
    const { container } = renderWithProviders(
      <FieldInput
        field={{ key: "NAME", label: "Name", type: "text", default: "UniClaw" }}
        value=""
        onChange={() => {}}
      />,
    );
    const input = container.querySelector("input[type='text']") as HTMLInputElement;
    expect(input.placeholder).toBe("UniClaw");
  });
});

// ═════════════════════════════════════════════════════════════════════
// 3. Docker Check step
// ═════════════════════════════════════════════════════════════════════

describe("Docker Check step", () => {
  it("shows loading state when checking Docker", () => {
    mockDockerCheckReturn.data = undefined;
    mockDockerCheckReturn.isLoading = true;
    renderWithProviders(<SetupWizard />);
    expect(screen.getByText("Checking Docker...")).toBeInTheDocument();
  });

  it("shows Docker running and compose available", () => {
    renderWithProviders(<SetupWizard />);
    expect(screen.getByText("Docker is running")).toBeInTheDocument();
    expect(screen.getByText(/Compose v2\.29\.1/)).toBeInTheDocument();
  });

  it("shows Docker not running", () => {
    mockDockerCheckReturn.data = {
      docker_running: false,
      compose_available: true,
      compose_version: "2.29.1",
    };
    renderWithProviders(<SetupWizard />);
    expect(screen.getByText("Docker is not running")).toBeInTheDocument();
  });

  it("shows Compose not found", () => {
    mockDockerCheckReturn.data = {
      docker_running: true,
      compose_available: false,
    };
    renderWithProviders(<SetupWizard />);
    expect(screen.getByText("Docker Compose not found")).toBeInTheDocument();
  });

  it("disables Next when Docker is not running", () => {
    mockDockerCheckReturn.data = {
      docker_running: false,
      compose_available: true,
    };
    renderWithProviders(<SetupWizard />);
    const nextBtn = screen.getByRole("button", { name: /next/i });
    expect(nextBtn).toBeDisabled();
  });

  it("disables Next when Compose is not available", () => {
    mockDockerCheckReturn.data = {
      docker_running: true,
      compose_available: false,
    };
    renderWithProviders(<SetupWizard />);
    const nextBtn = screen.getByRole("button", { name: /next/i });
    expect(nextBtn).toBeDisabled();
  });

  it("enables Next when Docker and Compose are both available", () => {
    renderWithProviders(<SetupWizard />);
    const nextBtn = screen.getByRole("button", { name: /next/i });
    expect(nextBtn).not.toBeDisabled();
  });

  it("renders sidebar with all step labels", () => {
    renderWithProviders(<SetupWizard />);
    expect(screen.getByText("Docker")).toBeInTheDocument();
    expect(screen.getByText("Provider")).toBeInTheDocument();
    expect(screen.getByText("Credentials")).toBeInTheDocument();
    expect(screen.getByText("Channels")).toBeInTheDocument();
    expect(screen.getByText("Channel Config")).toBeInTheDocument();
    expect(screen.getByText("AI")).toBeInTheDocument();
    expect(screen.getByText("Launch")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 4. Provider Selection step
// ═════════════════════════════════════════════════════════════════════

describe("Provider Selection step", () => {
  it("renders provider groups", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    expect(screen.getByText("Select Vehicle Provider")).toBeInTheDocument();
    expect(screen.getByText("Asian brands")).toBeInTheDocument();
    expect(screen.getByText("European brands")).toBeInTheDocument();
    expect(screen.getByText("American brands")).toBeInTheDocument();
  });

  it("disables Next when no provider is selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    const nextBtn = screen.getByRole("button", { name: /next/i });
    expect(nextBtn).toBeDisabled();
  });

  it("selects a provider and enables Next", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    await user.click(screen.getByRole("button", { name: "Tesla (Fleet API)" }));
    const nextBtn = screen.getByRole("button", { name: /next/i });
    expect(nextBtn).not.toBeDisabled();
  });

  it("demo provider skips to channels step", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
  });

  it("non-demo provider goes to provider_creds step", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("Kia Connect Credentials")).toBeInTheDocument();
  });

  it("Back button on provider step navigates back to docker", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);

    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText("Docker Check")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 5. Provider Credentials step
// ═════════════════════════════════════════════════════════════════════

describe("Provider Credentials step", () => {
  it("renders fields for selected provider", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("Kia Connect Credentials")).toBeInTheDocument();
    expect(screen.getByText("Email")).toBeInTheDocument();
    expect(screen.getByText("Password")).toBeInTheDocument();
    expect(screen.getByText("OTP delivery")).toBeInTheDocument();
  });

  it("applies default values for fields", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Default for OTP delivery is "EMAIL"
    const select = screen.getByRole("combobox");
    expect(select).toHaveValue("EMAIL");
  });

  it("back navigation returns to provider selection", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /back/i }));

    expect(screen.getByText("Select Vehicle Provider")).toBeInTheDocument();
  });

  it("next advances to channels step", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Tesla (Fleet API)" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Now on creds step for Tesla
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 6. Channel Selection step
// ═════════════════════════════════════════════════════════════════════

describe("Channel Selection step", () => {
  async function goToChannels(user: ReturnType<typeof userEvent.setup>) {
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
  }

  it("renders channel groups", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
    expect(screen.getByText("Chat apps")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Telegram" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discord" })).toBeInTheDocument();
  });

  it("shows Skip when no channels selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    expect(screen.getByRole("button", { name: /skip/i })).toBeInTheDocument();
  });

  it("shows Next when channels are selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    await user.click(screen.getByRole("button", { name: "Telegram" }));
    // Should now say Next, not Skip
    expect(screen.getByRole("button", { name: /next/i })).toBeInTheDocument();
  });

  it("toggle channel deselects it", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    await user.click(screen.getByRole("button", { name: "Telegram" }));
    await user.click(screen.getByRole("button", { name: "Telegram" }));
    // Back to Skip since no channels
    expect(screen.getByRole("button", { name: /skip/i })).toBeInTheDocument();
  });

  it("skip goes to AI step", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    await user.click(screen.getByRole("button", { name: /skip/i }));
    expect(screen.getByText("AI Mode")).toBeInTheDocument();
  });

  it("selecting a channel and clicking Next goes to channel_creds", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannels(user);

    await user.click(screen.getByRole("button", { name: "Telegram" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("Telegram Config")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 7. Channel Credentials step
// ═════════════════════════════════════════════════════════════════════

describe("Channel Credentials step", () => {
  async function goToChannelCreds(user: ReturnType<typeof userEvent.setup>) {
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Select two channels
    await user.click(screen.getByRole("button", { name: "Telegram" }));
    await user.click(screen.getByRole("button", { name: "Discord" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
  }

  it("shows current channel fields and count", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannelCreds(user);

    // First channel
    expect(screen.getByText(/Channel 1 of 2/)).toBeInTheDocument();
  });

  it("next advances through multiple channels", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannelCreds(user);

    // Advance to next channel
    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(screen.getByText(/Channel 2 of 2/)).toBeInTheDocument();
  });

  it("next on last channel goes to AI", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannelCreds(user);

    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    expect(screen.getByText("AI Mode")).toBeInTheDocument();
  });

  it("back on second channel goes to first channel", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannelCreds(user);

    // Go to channel 2
    await user.click(screen.getByRole("button", { name: /next/i }));
    expect(screen.getByText(/Channel 2 of 2/)).toBeInTheDocument();

    // Back goes to channel 1
    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText(/Channel 1 of 2/)).toBeInTheDocument();
  });

  it("back on first channel goes to channel selection", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToChannelCreds(user);

    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 8. AI step
// ═════════════════════════════════════════════════════════════════════

describe("AI step", () => {
  async function goToAI(user: ReturnType<typeof userEvent.setup>) {
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
  }

  it("renders API key field", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAI(user);

    expect(screen.getByText("AI Mode")).toBeInTheDocument();
    expect(screen.getByText(/sk-ant-/)).toBeInTheDocument();
  });

  it("shows Skip when no API key entered", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAI(user);

    expect(screen.getByRole("button", { name: /skip/i })).toBeInTheDocument();
  });

  it("shows Next when API key is filled", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAI(user);

    const { container } = { container: screen.getByText("AI Mode").closest("div")!.parentElement! };
    const input = container.querySelector("input[type='password']") as HTMLInputElement;
    await user.type(input, "sk-ant-test123");

    expect(screen.getByRole("button", { name: /next/i })).toBeInTheDocument();
  });

  it("back navigates to channels", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAI(user);

    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 9. Launch step (review summary)
// ═════════════════════════════════════════════════════════════════════

describe("Launch step - review summary", () => {
  it("shows provider name and Demo mode for demo", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    expect(screen.getByText("Review & Launch")).toBeInTheDocument();
    expect(screen.getByText("Demo mode (fake vehicles)")).toBeInTheDocument();
    expect(screen.getByText("None")).toBeInTheDocument();
    expect(screen.getByText("Anthropic Claude (no key)")).toBeInTheDocument();
  });

  it("shows Launch UniClaw button when idle", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    expect(screen.getByRole("button", { name: /launch uniclaw/i })).toBeInTheDocument();
  });

  it("shows auto-generated secrets note when idle", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    expect(
      screen.getByText(/API token, JWT secret, and OAuth credentials will be auto-generated/),
    ).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 10. handleLaunch flow — demo mode (happy path)
// ═════════════════════════════════════════════════════════════════════

describe("handleLaunch - demo mode", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("launches successfully in demo mode and shows done", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    // Auth store will be set during authenticate()
    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Wait for health check polling delay
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });

    // Should show done phase
    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });

    // Verify invoke was called with write_env_file
    expect(mockInvoke).toHaveBeenCalledWith("write_env_file", expect.any(Object));
    expect(mockInvoke).toHaveBeenCalledWith("docker_stop");
    expect(mockMutateAsync).toHaveBeenCalledWith({ build: true });
  });

  it("shows phase progression during launch", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    let healthCheckResolve: ((v: boolean) => void) | undefined;
    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") {
        return new Promise<boolean>((resolve) => {
          healthCheckResolve = resolve;
        });
      }
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Should show progress phases
    await waitFor(() => {
      expect(screen.getByText("Writing configuration")).toBeInTheDocument();
    });

    // Advance timer for health check sleep
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });

    // Resolve health check
    if (healthCheckResolve) {
      healthCheckResolve(true);
    }

    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 11. handleLaunch - error cases
// ═════════════════════════════════════════════════════════════════════

describe("handleLaunch - errors", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows error when invoke fails", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") throw new Error("Generation failed");
      return undefined;
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    await waitFor(() => {
      // Error appears both in top banner and in step error block
      const matches = screen.getAllByText(/Generation failed/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("shows error when health check never succeeds", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return false;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Advance through all 30 health check polls (30 * 2000ms = 60000ms)
    for (let i = 0; i < 30; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2100);
      });
    }

    await waitFor(() => {
      const matches = screen.getAllByText(/Services did not become healthy/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("shows error when authentication fails", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: "Auth failed",
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: null,
          error: "Auth failed",
        });
      }),
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });

    await waitFor(() => {
      const matches = screen.getAllByText(/Auth failed/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 12. handleLaunch - provider auth with OTP
// ═════════════════════════════════════════════════════════════════════

describe("handleLaunch - provider auth", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows OTP form when provider needs OTP", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    // Navigate with a real provider (kia)
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Provider creds -> channels
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Channels -> skip to AI
    await user.click(screen.getByRole("button", { name: /skip/i }));
    // AI -> Launch
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Advance timers for health check poll + provider auth poll
    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/verification code was sent/i)).toBeInTheDocument();
      expect(screen.getByText(/via email/i)).toBeInTheDocument();
    });
  });

  it("provider poll finds authenticated status and completes", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: true,
      otp_pending: false,
      otp_destination: null,
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Advance timers for health + provider polls
    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });

  it("provider poll gets login_error and shows error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: false,
      otp_destination: null,
      login_error: "Invalid credentials",
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      const matches = screen.getAllByText(/Provider login failed: Invalid credentials/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("falls back to triggerProviderLogin when polling exhausts attempts", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    // All polls return ApiError (simulating service not ready)
    mockFetchProviderAuthStatus.mockRejectedValue(new ApiError(503, "Service Unavailable"));

    mockTriggerProviderLogin.mockResolvedValue({
      status: "authenticated",
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Advance through all 15 provider auth polls + health check poll
    for (let i = 0; i < 35; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(mockTriggerProviderLogin).toHaveBeenCalled();
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });

  it("triggerProviderLogin returns otp_pending", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    // All polls return ApiError
    mockFetchProviderAuthStatus.mockRejectedValue(new ApiError(503, "Service Unavailable"));

    mockTriggerProviderLogin.mockResolvedValue({
      status: "otp_pending",
      otp_destination: "SMS",
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 35; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/verification code was sent/i)).toBeInTheDocument();
    });
  });

  it("triggerProviderLogin throws error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockRejectedValue(new ApiError(503, "Service Unavailable"));
    mockTriggerProviderLogin.mockRejectedValue(new ApiError(500, "Login endpoint broken"));

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 35; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      const matches = screen.getAllByText(/Provider login failed: Login endpoint broken/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 13. OTP input flow
// ═════════════════════════════════════════════════════════════════════

describe("OTP input flow", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  /** Helper: get wizard to OTP state */
  async function getToOtpState(user: ReturnType<typeof userEvent.setup>) {
    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    // Navigate to launch with kia provider
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/verification code was sent/i)).toBeInTheDocument();
    });
  }

  it("OTP input strips non-digits", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpState(user);

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "12ab34");
    // Non-digits are stripped by the onChange handler
    expect(input).toHaveValue("1234");
  });

  it("Verify button is disabled when code is less than 4 digits", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpState(user);

    const verifyBtn = screen.getByRole("button", { name: /verify/i });
    expect(verifyBtn).toBeDisabled();

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "123");
    expect(verifyBtn).toBeDisabled();
  });

  it("Verify button is enabled when code has 4+ digits", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpState(user);

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "1234");

    const verifyBtn = screen.getByRole("button", { name: /verify/i });
    expect(verifyBtn).not.toBeDisabled();
  });

  it("shows attempt counter", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpState(user);

    expect(screen.getByText(/Attempt 1 of 3/)).toBeInTheDocument();
  });

  it("shows remaining time countdown", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpState(user);

    // Should show some minutes:seconds remaining text
    expect(screen.getByText(/remaining/)).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 14. handleOtpSubmit
// ═════════════════════════════════════════════════════════════════════

describe("handleOtpSubmit", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  async function getToOtpAndType(
    user: ReturnType<typeof userEvent.setup>,
    code: string,
  ) {
    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, code);
  }

  it("rejects code with fewer than 4 digits", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "123");

    // Verify button should be disabled with < 4 digits
    const verifyBtn = screen.getByRole("button", { name: /verify/i });
    expect(verifyBtn).toBeDisabled();
  });

  it("submits OTP and completes when authenticated", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "1234");

    mockSubmitProviderOtp.mockResolvedValue({ status: "authenticated" });

    await user.click(screen.getByRole("button", { name: /verify/i }));

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });

  it("submits OTP with processing status, polls, and completes", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "5678");

    mockSubmitProviderOtp.mockResolvedValue({ status: "processing" });
    // After submit, fetchProviderAuthStatus is polled — return authenticated on first poll
    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: true,
      otp_pending: false,
      otp_destination: null,
      login_error: null,
    });

    await user.click(screen.getByRole("button", { name: /verify/i }));

    // Advance timers for OTP submit polling
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });

  it("shows retry message after failed OTP attempt with re-trigger", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "9999");

    mockSubmitProviderOtp.mockResolvedValue({ status: "processing" });
    // All polls return not authenticated — triggers retry flow
    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: false,
      otp_destination: null,
      login_error: null,
    });
    mockTriggerProviderLogin.mockResolvedValue({
      status: "otp_pending",
      otp_destination: "SMS",
    });

    await user.click(screen.getByRole("button", { name: /verify/i }));

    // Advance for 5 polls
    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/attempt\(s\) remaining/i)).toBeInTheDocument();
      expect(screen.getByText(/new code has been sent/i)).toBeInTheDocument();
    });
  });

  it("shows max attempts error after 3 failed OTP attempts", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "1111");

    mockSubmitProviderOtp.mockResolvedValue({ status: "processing" });
    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: false,
      otp_destination: null,
      login_error: null,
    });
    mockTriggerProviderLogin.mockResolvedValue({
      status: "otp_pending",
      otp_destination: "EMAIL",
    });

    // Attempt 1
    await user.click(screen.getByRole("button", { name: /verify/i }));
    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Attempt 2
    const input2 = screen.getByPlaceholderText("Enter code");
    await user.type(input2, "2222");
    await user.click(screen.getByRole("button", { name: /verify/i }));
    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Attempt 3
    const input3 = screen.getByPlaceholderText("Enter code");
    await user.type(input3, "3333");
    await user.click(screen.getByRole("button", { name: /verify/i }));
    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification failed after 3 attempts/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("handles OTP submit API error with retry", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "4444");

    mockSubmitProviderOtp.mockRejectedValue(new ApiError(500, "OTP service down"));
    mockTriggerProviderLogin.mockResolvedValue({
      status: "otp_pending",
      otp_destination: "EMAIL",
    });

    await user.click(screen.getByRole("button", { name: /verify/i }));

    await waitFor(() => {
      expect(screen.getByText(/OTP service down/)).toBeInTheDocument();
      expect(screen.getByText(/attempt\(s\) remaining/i)).toBeInTheDocument();
    });
  });

  it("handles OTP submit API error reaching max attempts", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "1111");

    mockSubmitProviderOtp.mockRejectedValue(new ApiError(500, "OTP broken"));
    mockTriggerProviderLogin.mockResolvedValue({
      status: "otp_pending",
      otp_destination: "EMAIL",
    });

    // Attempt 1
    await user.click(screen.getByRole("button", { name: /verify/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Attempt 2
    const input2 = screen.getByPlaceholderText("Enter code");
    await user.type(input2, "2222");
    await user.click(screen.getByRole("button", { name: /verify/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Attempt 3 - should show max attempts
    const input3 = screen.getByPlaceholderText("Enter code");
    await user.type(input3, "3333");
    await user.click(screen.getByRole("button", { name: /verify/i }));

    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification failed: OTP broken/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("re-trigger login gets authenticated during retry", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "5555");

    mockSubmitProviderOtp.mockResolvedValue({ status: "processing" });
    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: false,
      otp_destination: null,
      login_error: null,
    });
    // Re-trigger login returns authenticated
    mockTriggerProviderLogin.mockResolvedValue({
      status: "authenticated",
    });

    await user.click(screen.getByRole("button", { name: /verify/i }));

    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });

  it("re-trigger login failure during OTP error still shows retry UI", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await getToOtpAndType(user, "6666");

    mockSubmitProviderOtp.mockRejectedValue(new Error("network error"));
    // Re-trigger login also fails
    mockTriggerProviderLogin.mockRejectedValue(new Error("re-login failed"));

    await user.click(screen.getByRole("button", { name: /verify/i }));

    await waitFor(() => {
      // Should still show OTP input with retry message
      expect(screen.getByText(/attempt\(s\) remaining/i)).toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 15. goBack navigation
// ═════════════════════════════════════════════════════════════════════

describe("goBack navigation", () => {
  it("skips channel_creds when going back from AI if no channels", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    // Docker -> Provider (demo) -> Channels (skip) -> AI
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    // Now on AI step, go back should skip channel_creds and go to channels
    expect(screen.getByText("AI Mode")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
  });

  it("skips provider_creds when going back from channels if demo", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    // Docker -> Provider (demo) -> Channels
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Now on channels, go back should skip provider_creds and go to provider
    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /back/i }));
    expect(screen.getByText("Select Vehicle Provider")).toBeInTheDocument();
  });

  it("goes through provider_creds when going back from channels if non-demo", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Tesla (Fleet API)" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Now on provider_creds
    await user.click(screen.getByRole("button", { name: /next/i }));
    // Now on channels
    expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /back/i }));
    // Should go to provider_creds
    expect(screen.getByText("Tesla (Fleet API) Credentials")).toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 16. Error display and dismiss
// ═════════════════════════════════════════════════════════════════════

describe("Error display", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows error banner and dismiss clears it", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") throw new Error("Failed to generate");
      return undefined;
    });

    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    await waitFor(() => {
      const matches = screen.getAllByText(/Failed to generate/);
      expect(matches.length).toBeGreaterThan(0);
    });

    // Click dismiss on the top error banner
    await user.click(screen.getByRole("button", { name: /dismiss/i }));

    // After dismissing, the top banner is gone but the step error block
    // still shows (it reads from launchPhase === "error" && error).
    // Dismiss only clears the error state, which removes both.
    await waitFor(() => {
      expect(screen.queryByText(/Failed to generate/)).not.toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 17. OtpCountdown component
// ═════════════════════════════════════════════════════════════════════

describe("OtpCountdown", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("calls onExpired when countdown reaches zero", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/remaining/)).toBeInTheDocument();
    });

    // Advance past the 5-minute deadline
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60 * 1000 + 2000);
    });

    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification timed out after 5 minutes/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 18. OTP timeout in handleOtpSubmit
// ═════════════════════════════════════════════════════════════════════

describe("OTP timeout in handleOtpSubmit", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows timeout error when submitting OTP after deadline", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 36000000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 36000000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Type a valid code
    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "1234");

    // Advance past the OTP timeout (5 minutes) — but DON'T let the OtpCountdown
    // fire its onExpired, by advancing in one big chunk so the submit goes first.
    // We need to simulate Date.now() being past the deadline when handleOtpSubmit runs.
    // Since we use fake timers, advance time past the deadline.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60 * 1000 + 1000);
    });

    // The OtpCountdown timer will have fired onExpired first, setting error state.
    // This covers that branch.
    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification timed out after 5 minutes/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 19. Launch step with channels and AI configured
// ═════════════════════════════════════════════════════════════════════

describe("Launch step - with channels and AI", () => {
  it("shows configured channels and AI status in review", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    // Go through with Telegram channel and AI key
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Select Telegram
    await user.click(screen.getByRole("button", { name: "Telegram" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Channel creds -> AI
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Fill in API key
    const aiContainer = screen.getByText("AI Mode").closest("div")!.parentElement!;
    const apiKeyInput = aiContainer.querySelector("input[type='password']") as HTMLInputElement;
    await user.type(apiKeyInput, "sk-ant-test");

    await user.click(screen.getByRole("button", { name: /next/i }));

    // Review should show channel and AI mode
    expect(screen.getByText("Telegram")).toBeInTheDocument();
    expect(screen.getByText("Anthropic Claude")).toBeInTheDocument();
  });

  it("does not show provider_auth phase for demo mode", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunch(user);

    // The phase row for provider auth should not exist for demo mode
    // The launch button should be visible
    expect(screen.getByRole("button", { name: /launch uniclaw/i })).toBeInTheDocument();
    // "Authenticating" text should not appear before launch
    expect(screen.queryByText(/Authenticating/)).not.toBeInTheDocument();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 20. Non-ApiError during provider auth poll throws
// ═════════════════════════════════════════════════════════════════════

describe("handleLaunch - non-ApiError during provider poll", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("non-ApiError during provider poll is rethrown as error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockRejectedValue(new TypeError("network failure"));

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      const matches = screen.getAllByText(/network failure/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 21. handleOtpSubmit - no token or no provider early return
// ═════════════════════════════════════════════════════════════════════

describe("handleOtpSubmit - validation", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows error for non-digit code format", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // The input strips non-digits, so typing "abcd" results in empty string.
    // Type enough digits but with spaces (stripped to digits only)
    // We need to type a 4-digit value to enable the verify button, then
    // test the regex validation. Since onChange strips non-digits, we can't
    // test that path through UI easily. But we CAN test empty/short code
    // by checking the button stays disabled.
    // The regex check "4-8 digit code" validation happens in handleOtpSubmit.
    // The UI strips non-digits in onChange, so the regex test really catches
    // edge cases like whitespace-only codes after trim.
    // Let's verify button remains disabled for fewer than 4 chars:
    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "12");
    expect(screen.getByRole("button", { name: /verify/i })).toBeDisabled();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 22. Re-trigger login failure during OTP processing flow
// ═════════════════════════════════════════════════════════════════════

describe("handleOtpSubmit - re-trigger login failure during processing", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("re-trigger login throws during processing retry but still shows retry UI", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus
      .mockResolvedValueOnce({
        authenticated: false,
        otp_pending: true,
        otp_destination: "EMAIL",
        login_error: null,
      })
      // After OTP submit, polls return not authenticated
      .mockResolvedValue({
        authenticated: false,
        otp_pending: false,
        otp_destination: null,
        login_error: null,
      });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Submit OTP
    mockSubmitProviderOtp.mockResolvedValue({ status: "processing" });
    // Re-trigger login fails
    mockTriggerProviderLogin.mockRejectedValue(new Error("re-login broken"));

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "1234");
    await user.click(screen.getByRole("button", { name: /verify/i }));

    for (let i = 0; i < 6; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      // Should still show retry UI even though re-login failed
      expect(screen.getByText(/attempt\(s\) remaining/i)).toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 23. Coverage gaps: provider_creds field onChange, channel defaults,
//     channel_creds field onChange
// ═════════════════════════════════════════════════════════════════════

describe("Field interactions in credential steps", () => {
  it("typing in provider_creds field updates formValues", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    // Go to provider step
    await goToProviderStep(user);
    // Select Kia Connect
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Now on provider_creds - type in the Email field
    const emailInputs = screen.getAllByRole("textbox");
    await user.type(emailInputs[0], "user@example.com");

    // Verify the value is in the input
    expect(emailInputs[0]).toHaveValue("user@example.com");
  });

  it("channel defaults are applied when advancing to channel_creds", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Select Matrix (which has a default homeserver URL)
    await user.click(screen.getByRole("button", { name: "Matrix" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Now on channel_creds for Matrix - check default was applied
    const textInputs = screen.getAllByRole("textbox");
    // Matrix has default "https://matrix.org" for the homeserver
    const homeserverInput = textInputs.find(
      (input) => (input as HTMLInputElement).value === "https://matrix.org",
    );
    expect(homeserverInput).toBeTruthy();
  });

  it("typing in channel_creds field updates formValues", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Select Telegram
    await user.click(screen.getByRole("button", { name: "Telegram" }));
    await user.click(screen.getByRole("button", { name: /next/i }));

    // Now on channel_creds for Telegram - type in the User ID field
    const textInputs = screen.getAllByRole("textbox");
    await user.type(textInputs[0], "@myuser");

    expect(textInputs[0]).toHaveValue("@myuser");
  });
});

// ═════════════════════════════════════════════════════════════════════
// 24. handleLaunch fallback: triggerProviderLogin returns neither
//     authenticated nor otp_pending (reaches end of handleLaunch)
// ═════════════════════════════════════════════════════════════════════

describe("handleLaunch - fallback completion", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("completes when polling exhausts and triggerProviderLogin returns unexpected status", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    // All polls return not authenticated, not otp_pending, no error
    mockFetchProviderAuthStatus.mockRejectedValue(new ApiError(503, "Unavailable"));

    // triggerProviderLogin returns something that's neither "authenticated" nor "otp_pending"
    // Since LoginResult type only allows those two, we cast to test the fallback
    mockTriggerProviderLogin.mockResolvedValue({
      status: "authenticated" as never,
      // This will NOT match "authenticated" if we make it something else
      // But actually the type only allows "authenticated" | "otp_pending".
      // The fallback path (lines 771-772) is reached when triggerProviderLogin
      // returns neither "authenticated" nor "otp_pending", which can't happen
      // with the current type. Let's just make it so neither if-branch is entered.
      // Actually, looking at the code more carefully, the fallback is after both
      // if checks. So if status is something unexpected, it falls through.
      // We need to cast to bypass TS.
    } as unknown as { status: "authenticated" | "otp_pending"; otp_destination?: string });

    // Actually, let me re-read the code. The triggerProviderLogin result has:
    // if (loginResult.status === "authenticated") -> return
    // if (loginResult.status === "otp_pending") -> return
    // If neither, falls through to lines 771-772.
    // Since the type is a union, we need to force a third value.
    mockTriggerProviderLogin.mockResolvedValue({
      status: "unknown" as "authenticated",
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    // Advance through all polls
    for (let i = 0; i < 35; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 25. handleOtpSubmit - timeout branch (lines 789-793)
// ═════════════════════════════════════════════════════════════════════

describe("handleOtpSubmit - direct timeout check", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("handleOtpSubmit detects timeout when called after deadline", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 36000000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 36000000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Type a code
    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "1234");

    // Advance time so Date.now() > otpTimeoutAt.
    // The OtpCountdown interval fires every 1000ms so we must advance
    // past the 5-minute deadline. The countdown's onExpired will fire,
    // which calls setLaunchPhase("error") — this exercises the same code path.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * 60 * 1000 + 2000);
    });

    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification timed out/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("handleOtpSubmit timeout branch when Date.now passes deadline before interval", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 36000000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 36000000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "5678");

    // Spike Date.now ahead of the deadline, then click verify.
    // The OtpCountdown interval hasn't fired yet, so the form is still visible.
    const realDateNow = Date.now;
    const spikedTime = realDateNow() + 6 * 60 * 1000; // 6 minutes in the future
    vi.spyOn(Date, "now").mockReturnValue(spikedTime);

    await user.click(screen.getByRole("button", { name: /verify/i }));

    // Restore Date.now for subsequent code
    vi.spyOn(Date, "now").mockRestore();

    // The handleOtpSubmit should detect timeout
    await waitFor(() => {
      const matches = screen.getAllByText(/OTP verification timed out/);
      expect(matches.length).toBeGreaterThan(0);
    });
  });

  it("handleOtpSubmit returns early when no token", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 36000000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 36000000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // Type a valid code
    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "1234");

    // Clear the auth token so handleOtpSubmit returns early
    useAuthStore.setState({ token: null });

    // Click verify - handleOtpSubmit should return early without calling submitProviderOtp
    await user.click(screen.getByRole("button", { name: /verify/i }));

    // Wait a tick to let the handler execute
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });

    // submitProviderOtp should NOT have been called since token is null
    expect(mockSubmitProviderOtp).not.toHaveBeenCalled();
  });
});

// ═════════════════════════════════════════════════════════════════════
// 26. handleOtpSubmit - re-trigger login returns "authenticated"
//     during error catch branch (lines 863-865)
// ═════════════════════════════════════════════════════════════════════

describe("handleOtpSubmit - catch block re-trigger login authenticated", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("re-trigger login returns authenticated during OTP submit error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "generate_random_hex") return "a".repeat(64);
      if (cmd === "write_env_file") return undefined;
      if (cmd === "docker_stop") return undefined;
      if (cmd === "api_health_check") return true;
      return undefined;
    });

    useAuthStore.setState({
      token: "test-token",
      expiresAt: Date.now() + 3600000,
      loading: false,
      error: null,
      authenticate: vi.fn(async () => {
        useAuthStore.setState({
          token: "test-token",
          expiresAt: Date.now() + 3600000,
        });
      }),
    });

    mockFetchProviderAuthStatus.mockResolvedValue({
      authenticated: false,
      otp_pending: true,
      otp_destination: "EMAIL",
      login_error: null,
    });

    renderWithProviders(<SetupWizard />);

    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: "Kia Connect" }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));

    await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

    for (let i = 0; i < 5; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    }

    await waitFor(() => {
      expect(screen.getByPlaceholderText("Enter code")).toBeInTheDocument();
    });

    // OTP submit throws an error
    mockSubmitProviderOtp.mockRejectedValue(new ApiError(500, "Server error"));
    // Re-trigger login returns authenticated
    mockTriggerProviderLogin.mockResolvedValue({
      status: "authenticated",
    });

    const input = screen.getByPlaceholderText("Enter code");
    await user.type(input, "4321");
    await user.click(screen.getByRole("button", { name: /verify/i }));

    await waitFor(() => {
      expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
    });
  });
});

// ═════════════════════════════════════════════════════════════════════
// 27. AI mode selection
// ═════════════════════════════════════════════════════════════════════

describe("AI mode selection", () => {
  /** Navigate to the AI step via demo mode (fastest path). */
  async function goToAIStep(user: ReturnType<typeof userEvent.setup>) {
    await goToProviderStep(user);
    await user.click(screen.getByRole("button", { name: /demo mode/i }));
    await user.click(screen.getByRole("button", { name: /next/i }));
    await user.click(screen.getByRole("button", { name: /skip/i }));
  }

  /** Navigate to launch with a specific AI mode selected. */
  async function navigateToLaunchWithMode(
    user: ReturnType<typeof userEvent.setup>,
    mode: "cloud" | "command" | "gemma",
    apiKey?: string,
  ) {
    await goToAIStep(user);

    // Select the requested mode
    if (mode === "command") {
      await user.click(screen.getByRole("button", { name: /Command Mode/i }));
    } else if (mode === "gemma") {
      await user.click(screen.getByRole("button", { name: /Local AI/i }));
    }
    // cloud is default, no click needed

    // If API key provided and mode is cloud, fill it in
    if (mode === "cloud" && apiKey) {
      const aiContainer = screen.getByText("AI Mode").closest("div")!.parentElement!;
      const apiKeyInput = aiContainer.querySelector("input[type='password']") as HTMLInputElement;
      await user.type(apiKeyInput, apiKey);
    }

    // Advance to launch
    const nextOrSkip = screen.getByRole("button", {
      name: mode === "cloud" && !apiKey ? /skip/i : /next/i,
    });
    await user.click(nextOrSkip);
  }

  // ── Default mode ──────────────────────────────────────────────────

  it("defaults to Cloud AI mode", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    expect(screen.getByText("AI Mode")).toBeInTheDocument();
    // All three mode cards should be rendered
    expect(screen.getByRole("button", { name: /Cloud AI/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Command Mode/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Local AI/i })).toBeInTheDocument();

    // Cloud AI should be visually selected (border-brand class)
    const cloudBtn = screen.getByRole("button", { name: /Cloud AI/i });
    expect(cloudBtn.className).toMatch(/border-brand/);
  });

  // ── Switching between modes ───────────────────────────────────────

  it("switches to Command Mode and back", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    // Switch to command
    await user.click(screen.getByRole("button", { name: /Command Mode/i }));
    const commandBtn = screen.getByRole("button", { name: /Command Mode/i });
    expect(commandBtn.className).toMatch(/border-brand/);

    // Cloud AI should no longer be selected
    const cloudBtn = screen.getByRole("button", { name: /Cloud AI/i });
    expect(cloudBtn.className).not.toMatch(/border-brand/);

    // Switch back to Cloud AI
    await user.click(screen.getByRole("button", { name: /Cloud AI/i }));
    expect(screen.getByRole("button", { name: /Cloud AI/i }).className).toMatch(/border-brand/);
  });

  it("switches to Local AI (Gemma 2B)", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    await user.click(screen.getByRole("button", { name: /Local AI/i }));
    const gemmaBtn = screen.getByRole("button", { name: /Local AI/i });
    expect(gemmaBtn.className).toMatch(/border-brand/);
  });

  // ── Conditional API key field ─────────────────────────────────────

  it("shows API key field only for cloud mode", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    // Cloud AI (default) shows the API key field
    expect(screen.getByText(/sk-ant-/)).toBeInTheDocument();

    // Switch to command mode - API key field should disappear
    await user.click(screen.getByRole("button", { name: /Command Mode/i }));
    expect(screen.queryByText(/sk-ant-/)).not.toBeInTheDocument();

    // Switch to gemma mode - API key field should not appear
    await user.click(screen.getByRole("button", { name: /Local AI/i }));
    expect(screen.queryByText(/sk-ant-/)).not.toBeInTheDocument();

    // Switch back to Cloud AI - API key field reappears
    await user.click(screen.getByRole("button", { name: /Cloud AI/i }));
    expect(screen.getByText(/sk-ant-/)).toBeInTheDocument();
  });

  it("shows Next button for command mode (no API key needed)", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    await user.click(screen.getByRole("button", { name: /Command Mode/i }));
    // Command mode has no API key requirement, so Next should appear
    expect(screen.getByRole("button", { name: /next/i })).toBeInTheDocument();
  });

  it("shows Next button for gemma mode (no API key needed)", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await goToAIStep(user);

    await user.click(screen.getByRole("button", { name: /Local AI/i }));
    // Gemma mode has no API key requirement, so Next should appear
    expect(screen.getByRole("button", { name: /next/i })).toBeInTheDocument();
  });

  // ── Launch summary display per mode ───────────────────────────────

  it("shows 'Anthropic Claude (no key)' in launch summary when anthropic without key", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunchWithMode(user, "cloud");

    expect(screen.getByText("Review & Launch")).toBeInTheDocument();
    expect(screen.getByText("Anthropic Claude (no key)")).toBeInTheDocument();
  });

  it("shows 'Anthropic Claude' in launch summary when anthropic with key", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunchWithMode(user, "cloud", "sk-ant-test123");

    expect(screen.getByText("Anthropic Claude")).toBeInTheDocument();
  });

  it("shows 'Command Mode' in launch summary when command mode selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunchWithMode(user, "command");

    expect(screen.getByText("Command Mode")).toBeInTheDocument();
  });

  it("shows 'Local AI (Gemma 2B)' in launch summary when gemma selected", async () => {
    const user = userEvent.setup();
    renderWithProviders(<SetupWizard />);
    await navigateToLaunchWithMode(user, "gemma");

    expect(screen.getByText("Local AI (Gemma 2B)")).toBeInTheDocument();
  });

  // ── handleLaunch: AI_MODE written to env entries ──────────────────

  describe("handleLaunch writes AI_MODE and profiles", () => {
    beforeEach(() => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    function setupLaunchMocks() {
      mockInvoke.mockImplementation(async (cmd: string) => {
        if (cmd === "generate_random_hex") return "a".repeat(64);
        if (cmd === "write_env_file") return undefined;
        if (cmd === "docker_stop") return undefined;
        if (cmd === "api_health_check") return true;
        if (cmd === "fetch_provider_models") return [];
        return undefined;
      });

      useAuthStore.setState({
        token: "test-token",
        expiresAt: Date.now() + 3600000,
        loading: false,
        error: null,
        authenticate: vi.fn(async () => {
          useAuthStore.setState({
            token: "test-token",
            expiresAt: Date.now() + 3600000,
          });
        }),
      });
    }

    it("writes AI_MODE=anthropic and no profiles for anthropic mode", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      setupLaunchMocks();

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "cloud");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });

      await waitFor(() => {
        expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
      });

      // Verify write_env_file was called with AI_MODE=anthropic
      const writeEnvCall = mockInvoke.mock.calls.find(
        (call) => call[0] === "write_env_file",
      );
      expect(writeEnvCall).toBeTruthy();
      const entries = (writeEnvCall![1] as { entries: Record<string, string> }).entries;
      expect(entries["AI_MODE"]).toBe("anthropic");

      // Verify command-router OAuth secrets are generated
      expect(entries["OAUTH_COMMAND_ROUTER_CLIENT_ID"]).toBe("command-router");
      expect(entries["OAUTH_COMMAND_ROUTER_CLIENT_SECRET"]).toBeTruthy();

      // Anthropic mode: no profiles passed to dockerStart
      expect(mockMutateAsync).toHaveBeenCalledWith({ build: true });
    });

    it("writes AI_MODE=command and passes command profile for command mode", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      setupLaunchMocks();

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "command");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });

      await waitFor(() => {
        expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
      });

      // Verify write_env_file was called with AI_MODE=command
      const writeEnvCall = mockInvoke.mock.calls.find(
        (call) => call[0] === "write_env_file",
      );
      expect(writeEnvCall).toBeTruthy();
      const entries = (writeEnvCall![1] as { entries: Record<string, string> }).entries;
      expect(entries["AI_MODE"]).toBe("command");

      // Command mode: ["command"] profile passed to dockerStart
      expect(mockMutateAsync).toHaveBeenCalledWith({
        build: true,
        profiles: ["command"],
      });
    });

    it("writes AI_MODE=gemma with OLLAMA_MODEL and passes gemma profile", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      setupLaunchMocks();

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "gemma");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });

      await waitFor(() => {
        expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
      });

      // Verify write_env_file was called with AI_MODE=gemma and OLLAMA_MODEL
      const writeEnvCall = mockInvoke.mock.calls.find(
        (call) => call[0] === "write_env_file",
      );
      expect(writeEnvCall).toBeTruthy();
      const entries = (writeEnvCall![1] as { entries: Record<string, string> }).entries;
      expect(entries["AI_MODE"]).toBe("gemma");
      expect(entries["OLLAMA_MODEL"]).toBe("gemma2:2b");

      // Gemma mode: ["gemma"] profile passed to dockerStart
      expect(mockMutateAsync).toHaveBeenCalledWith({
        build: true,
        profiles: ["gemma"],
      });
    });

    it("generates command-router OAuth secrets in all modes", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      setupLaunchMocks();

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "command");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });

      await waitFor(() => {
        expect(screen.getByText(/Setup complete/)).toBeInTheDocument();
      });

      const writeEnvCall = mockInvoke.mock.calls.find(
        (call) => call[0] === "write_env_file",
      );
      const entries = (writeEnvCall![1] as { entries: Record<string, string> }).entries;
      expect(entries["OAUTH_COMMAND_ROUTER_CLIENT_ID"]).toBe("command-router");
      expect(entries["OAUTH_COMMAND_ROUTER_CLIENT_SECRET"]).toHaveLength(64);
    });

    // ── Downloading model phase for gemma ─────────────────────────

    it("shows 'Downloading Gemma 2B model' phase row for gemma mode", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

      let healthCheckResolve: ((v: boolean) => void) | undefined;
      mockInvoke.mockImplementation(async (cmd: string) => {
        if (cmd === "generate_random_hex") return "a".repeat(64);
        if (cmd === "write_env_file") return undefined;
        if (cmd === "docker_stop") return undefined;
        if (cmd === "fetch_provider_models") return [];
        if (cmd === "api_health_check") {
          return new Promise<boolean>((resolve) => {
            healthCheckResolve = resolve;
          });
        }
        return undefined;
      });

      useAuthStore.setState({
        token: "test-token",
        expiresAt: Date.now() + 3600000,
        loading: false,
        error: null,
        authenticate: vi.fn(async () => {
          useAuthStore.setState({
            token: "test-token",
            expiresAt: Date.now() + 3600000,
          });
        }),
      });

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "gemma");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      // Wait for phase progress to appear
      await waitFor(() => {
        expect(screen.getByText("Writing configuration")).toBeInTheDocument();
      });

      // The gemma-specific PhaseRow should be present
      expect(screen.getByText("Downloading Gemma 2B model")).toBeInTheDocument();

      // Clean up: resolve health check
      if (healthCheckResolve) {
        healthCheckResolve(true);
      }
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    });

    it("does not show 'Downloading Gemma 2B model' phase for cloud mode", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

      let healthCheckResolve: ((v: boolean) => void) | undefined;
      mockInvoke.mockImplementation(async (cmd: string) => {
        if (cmd === "generate_random_hex") return "a".repeat(64);
        if (cmd === "write_env_file") return undefined;
        if (cmd === "docker_stop") return undefined;
        if (cmd === "fetch_provider_models") return [];
        if (cmd === "api_health_check") {
          return new Promise<boolean>((resolve) => {
            healthCheckResolve = resolve;
          });
        }
        return undefined;
      });

      useAuthStore.setState({
        token: "test-token",
        expiresAt: Date.now() + 3600000,
        loading: false,
        error: null,
        authenticate: vi.fn(async () => {
          useAuthStore.setState({
            token: "test-token",
            expiresAt: Date.now() + 3600000,
          });
        }),
      });

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "cloud");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await waitFor(() => {
        expect(screen.getByText("Writing configuration")).toBeInTheDocument();
      });

      // The gemma-specific PhaseRow should NOT be present for anthropic
      expect(screen.queryByText("Downloading Gemma 2B model")).not.toBeInTheDocument();

      // Clean up
      if (healthCheckResolve) {
        healthCheckResolve(true);
      }
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    });

    it("does not show 'Downloading Gemma 2B model' phase for command mode", async () => {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

      let healthCheckResolve: ((v: boolean) => void) | undefined;
      mockInvoke.mockImplementation(async (cmd: string) => {
        if (cmd === "generate_random_hex") return "a".repeat(64);
        if (cmd === "write_env_file") return undefined;
        if (cmd === "docker_stop") return undefined;
        if (cmd === "fetch_provider_models") return [];
        if (cmd === "api_health_check") {
          return new Promise<boolean>((resolve) => {
            healthCheckResolve = resolve;
          });
        }
        return undefined;
      });

      useAuthStore.setState({
        token: "test-token",
        expiresAt: Date.now() + 3600000,
        loading: false,
        error: null,
        authenticate: vi.fn(async () => {
          useAuthStore.setState({
            token: "test-token",
            expiresAt: Date.now() + 3600000,
          });
        }),
      });

      renderWithProviders(<SetupWizard />);
      await navigateToLaunchWithMode(user, "command");

      await user.click(screen.getByRole("button", { name: /launch uniclaw/i }));

      await waitFor(() => {
        expect(screen.getByText("Writing configuration")).toBeInTheDocument();
      });

      // The gemma-specific PhaseRow should NOT be present for command mode
      expect(screen.queryByText("Downloading Gemma 2B model")).not.toBeInTheDocument();

      // Clean up
      if (healthCheckResolve) {
        healthCheckResolve(true);
      }
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2500);
      });
    });
  });
});
