import { describe, it, expect, vi, beforeEach } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { authenticateTeslaPersonalAutomated } from "./teslaOAuth";
import { authenticateTeslaPersonal } from "../api/providers";

vi.mock("../api/providers", () => ({
  authenticateTeslaPersonal: vi.fn(),
}));

const mockInvoke = vi.mocked(invoke);
const mockListen = vi.mocked(listen);
const mockAuthenticateTeslaPersonal = vi.mocked(authenticateTeslaPersonal);

type ListenerMap = Record<string, (event: { payload: any }) => void>;

function setupEventListeners() {
  const handlers: ListenerMap = {};
  const unlistenFns: Array<ReturnType<typeof vi.fn>> = [];

  mockListen.mockImplementation(async (eventName: string, handler: any) => {
    handlers[eventName] = handler;
    const unlisten = vi.fn();
    unlistenFns.push(unlisten);
    return unlisten;
  });

  return { handlers, unlistenFns };
}

describe("authenticateTeslaPersonalAutomated", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("returns immediately when first auth call is already authenticated", async () => {
    mockAuthenticateTeslaPersonal.mockResolvedValueOnce({
      status: "authenticated",
      message: "ok",
      provider_id: "tesla_personal",
    });

    const result = await authenticateTeslaPersonalAutomated("test-token");

    expect(result.status).toBe("authenticated");
    expect(mockAuthenticateTeslaPersonal).toHaveBeenCalledTimes(1);
    expect(mockAuthenticateTeslaPersonal).toHaveBeenCalledWith("test-token", undefined, false);
    expect(mockInvoke).not.toHaveBeenCalled();
  });

  it("opens Tesla auth window and completes callback flow from tesla-oauth-callback event", async () => {
    const { handlers, unlistenFns } = setupEventListeners();

    mockAuthenticateTeslaPersonal
      .mockResolvedValueOnce({
        status: "oauth_required",
        message: "need oauth",
        authorization_url: "https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi",
      })
      .mockResolvedValueOnce({
        status: "authenticated",
        message: "ok",
        provider_id: "tesla_personal",
      });

    mockInvoke.mockResolvedValue(undefined);

    const promise = authenticateTeslaPersonalAutomated("token-123", true);

    await Promise.resolve();

    handlers["tesla-oauth-callback"]({
      payload: { callback_url: "https://auth.tesla.com/void/callback?code=abc" },
    });

    const result = await promise;

    expect(result.status).toBe("authenticated");
    expect(mockInvoke).toHaveBeenCalledWith("start_tesla_oauth_window", {
      authorizationUrl: "https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi",
    });
    expect(mockAuthenticateTeslaPersonal).toHaveBeenNthCalledWith(1, "token-123", undefined, true);
    expect(mockAuthenticateTeslaPersonal).toHaveBeenNthCalledWith(
      2,
      "token-123",
      "https://auth.tesla.com/void/callback?code=abc",
    );
    expect(unlistenFns).toHaveLength(2);
    expect(unlistenFns[0]).toHaveBeenCalledTimes(1);
    expect(unlistenFns[1]).toHaveBeenCalledTimes(1);
  });

  it("supports oauth-callback deep-link event payload", async () => {
    const { handlers } = setupEventListeners();

    mockAuthenticateTeslaPersonal
      .mockResolvedValueOnce({
        status: "oauth_required",
        message: "need oauth",
        authorization_url: "https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi",
      })
      .mockResolvedValueOnce({
        status: "authenticated",
        message: "ok",
        provider_id: "tesla_personal",
      });

    mockInvoke.mockResolvedValue(undefined);

    const promise = authenticateTeslaPersonalAutomated("token-xyz");

    await Promise.resolve();

    handlers["oauth-callback"]({
      payload: { code: "code-value", state: "state-value" },
    });

    await promise;

    expect(mockAuthenticateTeslaPersonal).toHaveBeenNthCalledWith(
      2,
      "token-xyz",
      "uniclaw://oauth/callback?code=code-value&state=state-value",
    );
  });

  it("throws when oauth is not required and auth did not complete", async () => {
    mockAuthenticateTeslaPersonal.mockResolvedValueOnce({
      status: "failed",
      message: "Tesla auth failed",
    });

    await expect(authenticateTeslaPersonalAutomated("token")).rejects.toThrow(
      "Tesla auth failed",
    );
    expect(mockInvoke).not.toHaveBeenCalled();
  });

  it("throws when callback exchange does not authenticate", async () => {
    const { handlers } = setupEventListeners();

    mockAuthenticateTeslaPersonal
      .mockResolvedValueOnce({
        status: "oauth_required",
        message: "need oauth",
        authorization_url: "https://auth.tesla.com/oauth2/v3/authorize?client_id=ownerapi",
      })
      .mockResolvedValueOnce({
        status: "oauth_required",
        message: "still pending",
      });

    mockInvoke.mockResolvedValue(undefined);

    const promise = authenticateTeslaPersonalAutomated("token");

    await Promise.resolve();

    handlers["tesla-oauth-callback"]({
      payload: { callback_url: "https://auth.tesla.com/void/callback?code=abc" },
    });

    await expect(promise).rejects.toThrow("still pending");
  });
});
