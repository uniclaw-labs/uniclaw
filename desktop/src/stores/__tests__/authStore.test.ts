import { describe, it, expect, vi, beforeEach } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { useAuthStore } from "../authStore";

const mockInvoke = vi.mocked(invoke);

describe("authStore", () => {
  beforeEach(() => {
    mockInvoke.mockReset();
    useAuthStore.setState({ token: null, expiresAt: null, loading: false, error: null });
  });

  it("has correct initial state", () => {
    const state = useAuthStore.getState();
    expect(state.token).toBeNull();
    expect(state.expiresAt).toBeNull();
    expect(state.loading).toBe(false);
    expect(state.error).toBeNull();
  });

  it("authenticate sets token on success", async () => {
    mockInvoke.mockResolvedValue({
      access_token: "test-token",
      token_type: "bearer",
      expires_in: 3600,
      scope: "read",
    });

    await useAuthStore.getState().authenticate("cid", "csec");

    const state = useAuthStore.getState();
    expect(state.token).toBe("test-token");
    expect(state.expiresAt).toBeGreaterThan(Date.now());
    expect(state.loading).toBe(false);
    expect(state.error).toBeNull();
  });

  it("authenticate sets error on failure", async () => {
    mockInvoke.mockRejectedValue(new Error("network error"));

    await useAuthStore.getState().authenticate("cid", "csec");

    const state = useAuthStore.getState();
    expect(state.token).toBeNull();
    expect(state.error).toContain("network error");
    expect(state.loading).toBe(false);
  });

  it("authenticate sets loading while in progress", () => {
    mockInvoke.mockImplementation(() => new Promise(() => {})); // never resolves
    useAuthStore.getState().authenticate("cid", "csec");
    expect(useAuthStore.getState().loading).toBe(true);
  });

  it("getToken returns token when not expired", () => {
    useAuthStore.setState({
      token: "valid",
      expiresAt: Date.now() + 60_000,
    });
    expect(useAuthStore.getState().getToken()).toBe("valid");
  });

  it("getToken returns null when expired", () => {
    useAuthStore.setState({
      token: "expired",
      expiresAt: Date.now() - 1000,
    });
    expect(useAuthStore.getState().getToken()).toBeNull();
    // Clears the token
    expect(useAuthStore.getState().token).toBeNull();
  });

  it("getToken returns null when no token", () => {
    expect(useAuthStore.getState().getToken()).toBeNull();
  });

  it("clear resets token and error", () => {
    useAuthStore.setState({
      token: "tok",
      expiresAt: Date.now() + 60_000,
      error: "some error",
    });
    useAuthStore.getState().clear();
    const state = useAuthStore.getState();
    expect(state.token).toBeNull();
    expect(state.expiresAt).toBeNull();
    expect(state.error).toBeNull();
  });
});
