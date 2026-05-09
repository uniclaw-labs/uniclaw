import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import App from "../../App";
import { useAuthStore } from "../../stores/authStore";
import { mockStore } from "../setup";
import { invoke } from "@tauri-apps/api/core";

const mockInvoke = vi.mocked(invoke);

const originalFetch = globalThis.fetch;
let mockFetch: ReturnType<typeof vi.fn>;

function createWrapper(initialEntries: string[] = ["/setup"]) {
  const qc = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={initialEntries}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

function renderApp(initialEntries: string[] = ["/setup"]) {
  const Wrapper = createWrapper(initialEntries);
  return render(
    <Wrapper>
      <App />
    </Wrapper>,
  );
}

describe("SetupWizard integration flow", () => {
  beforeEach(() => {
    // Setup store mocks — not yet completed
    mockStore.get.mockResolvedValue(null);
    mockStore.set.mockResolvedValue(undefined);
    mockStore.save.mockResolvedValue(undefined);

    // Docker check passes by default
    mockInvoke.mockImplementation(async (cmd: string) => {
      if (cmd === "is_project_dir_configured") return true;
      if (cmd === "docker_check") {
        return { docker_running: true, compose_available: true, compose_version: "2.29.0" };
      }
      if (cmd === "docker_status") {
        return { services: [], compose_available: true };
      }
      return null;
    });

    // No auth token initially
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: null,
    });

    mockFetch = vi.fn(async () => {
      return new Response("Not Found", { status: 404 });
    });
    globalThis.fetch = mockFetch as unknown as typeof fetch;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    mockInvoke.mockReset();
    mockStore.get.mockReset();
    mockStore.set.mockReset();
    mockStore.save.mockReset();
    useAuthStore.setState({
      token: null,
      expiresAt: null,
      loading: false,
      error: null,
    });
  });

  it("shows Docker check step first", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Wait for docker check query to resolve and render
    await waitFor(() => {
      expect(screen.getByText("Docker is running")).toBeInTheDocument();
    });

    expect(screen.getByText("Docker Check")).toBeInTheDocument();
  });

  it("navigates from Docker step to Provider selection", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Wait for Docker step to render
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });

    // Click Next
    const nextButton = screen.getByText("Next");
    await user.click(nextButton);

    // Should show provider selection
    await waitFor(() => {
      expect(screen.getByText("Kia Connect")).toBeInTheDocument();
    });

    // Verify multiple providers are shown
    expect(screen.getByText("Tesla (Fleet API)")).toBeInTheDocument();
    expect(screen.getByText("Demo mode (fake vehicles)")).toBeInTheDocument();
  });

  it("selects demo provider and skips credentials step", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Step 1: Docker — wait and advance
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
    await user.click(screen.getByText("Next"));

    // Step 2: Provider — select Demo
    await waitFor(() => {
      expect(screen.getByText("Demo mode (fake vehicles)")).toBeInTheDocument();
    });
    await user.click(screen.getByText("Demo mode (fake vehicles)"));
    await user.click(screen.getByText("Next"));

    // Should skip credentials and go to channels step
    await waitFor(() => {
      expect(screen.getByText("Messaging Channels")).toBeInTheDocument();
    });
  });

  it("shows provider credential fields for Kia", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Docker step
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
    await user.click(screen.getByText("Next"));

    // Provider step — select Kia
    await waitFor(() => {
      expect(screen.getByText("Kia Connect")).toBeInTheDocument();
    });
    await user.click(screen.getByText("Kia Connect"));
    await user.click(screen.getByText("Next"));

    // Credentials step — should show Kia fields
    await waitFor(() => {
      expect(screen.getByText("Email")).toBeInTheDocument();
    });
    expect(screen.getByText("Password")).toBeInTheDocument();
    expect(screen.getByText("OTP delivery")).toBeInTheDocument();
  });

  it("redirects to setup when setup_complete is false", async () => {
    mockStore.get.mockImplementation(async (key: string) => {
      if (key === "setup_complete") return false;
      return null;
    });

    // Try to navigate to dashboard
    renderApp(["/"]);

    // Should be redirected to setup wizard (deploy_mode step shown first)
    await waitFor(() => {
      expect(screen.getByText("Deployment Mode")).toBeInTheDocument();
    });
  });

  it("shows channel selection after credentials", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Docker
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
    await user.click(screen.getByText("Next"));

    // Provider — select Demo (no credentials)
    await waitFor(() => {
      expect(screen.getByText("Demo mode (fake vehicles)")).toBeInTheDocument();
    });
    await user.click(screen.getByText("Demo mode (fake vehicles)"));
    await user.click(screen.getByText("Next"));

    // Channels step
    await waitFor(() => {
      expect(screen.getByText("Telegram")).toBeInTheDocument();
    });
    expect(screen.getByText("Discord")).toBeInTheDocument();
    expect(screen.getByText("Slack")).toBeInTheDocument();
    expect(screen.getByText("WhatsApp Web")).toBeInTheDocument();
  });

  it("proceeds through wizard to AI step with demo provider", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Docker
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
    await user.click(screen.getByText("Next"));

    // Provider — Demo
    await waitFor(() => {
      expect(screen.getByText("Demo mode (fake vehicles)")).toBeInTheDocument();
    });
    await user.click(screen.getByText("Demo mode (fake vehicles)"));
    await user.click(screen.getByText("Next"));

    // Channels — skip (no channels selected, button says "Skip")
    await waitFor(() => {
      expect(screen.getByText("Telegram")).toBeInTheDocument();
    });
    await user.click(screen.getByText("Skip"));

    // AI step — renders the "AI Mode" card
    await waitFor(() => {
      expect(screen.getByText("AI Mode")).toBeInTheDocument();
    });
  });

  it("can go back through steps", async () => {
    const user = userEvent.setup();
    renderApp();

    // Navigate past deploy mode step
    await waitFor(() => screen.getByRole("button", { name: /continue/i }));
    await user.click(screen.getByRole("button", { name: /continue/i }));

    // Docker
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
    await user.click(screen.getByText("Next"));

    // Provider
    await waitFor(() => {
      expect(screen.getByText("Kia Connect")).toBeInTheDocument();
    });

    // Go back
    await user.click(screen.getByText("Back"));

    // Should be back at Docker step
    await waitFor(() => {
      expect(screen.getByText(/Docker is running/i)).toBeInTheDocument();
    });
  });
});
