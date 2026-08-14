import { beforeEach, describe, expect, it, vi } from "vitest";

import { getStepUpProof } from "../webauthn";
import * as client from "../client";

vi.mock("../client", () => ({
  apiFetch: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;

    constructor(status: number, message: string) {
      super(message);
      this.status = status;
      this.name = "ApiError";
    }
  },
}));

const mockApiFetch = vi.mocked(client.apiFetch);

describe("getStepUpProof", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    vi.restoreAllMocks();
    Object.defineProperty(window, "PublicKeyCredential", {
      configurable: true,
      value: class PublicKeyCredentialMock {},
    });
    Object.defineProperty(navigator, "credentials", {
      configurable: true,
      value: {
        create: vi.fn(),
        get: vi.fn(),
      },
    });
  });

  it("auto-registers WebAuthn credential when none exists", async () => {
    const ApiErrorCtor = client.ApiError;
    mockApiFetch
      .mockRejectedValueOnce(
        new ApiErrorCtor(409, "No WebAuthn credentials registered"),
      )
      .mockResolvedValueOnce({
        options: {
          challenge: "Y2hhbGxlbmdl",
          rp: { id: "localhost", name: "UniClaw" },
          user: { id: "ZGVza3RvcA", name: "desktop", displayName: "desktop" },
          pubKeyCredParams: [{ type: "public-key", alg: -7 }],
        },
      })
      .mockResolvedValueOnce({ status: "registered", credential_id: "cred-1" })
      .mockResolvedValueOnce({
        options: {
          challenge: "YXV0aC1jaGFsbGVuZ2U",
          rpId: "localhost",
          allowCredentials: [{ id: "Y3JlZC1pZA", type: "public-key" }],
        },
      });

    const createSpy = vi.spyOn(navigator.credentials, "create").mockResolvedValue({
      id: "cred-1",
      rawId: new Uint8Array([1, 2, 3]).buffer,
      type: "public-key",
      response: {
        clientDataJSON: new Uint8Array([4, 5]).buffer,
        attestationObject: new Uint8Array([6, 7]).buffer,
      },
    } as unknown as PublicKeyCredential);

    const getSpy = vi.spyOn(navigator.credentials, "get").mockResolvedValue({
      id: "cred-1",
      rawId: new Uint8Array([8, 9]).buffer,
      type: "public-key",
      response: {
        authenticatorData: new Uint8Array([10]).buffer,
        clientDataJSON: new Uint8Array([11]).buffer,
        signature: new Uint8Array([12]).buffer,
        userHandle: null,
      },
    } as unknown as PublicKeyCredential);

    const proof = await getStepUpProof("tok");

    expect(createSpy).toHaveBeenCalledOnce();
    expect(getSpy).toHaveBeenCalledOnce();
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      1,
      "/webauthn/authenticate/begin",
      { method: "POST", token: "tok" },
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      2,
      "/webauthn/register/begin",
      { method: "POST", token: "tok" },
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      3,
      "/webauthn/register/finish",
      expect.objectContaining({ method: "POST", token: "tok" }),
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      4,
      "/webauthn/authenticate/begin",
      { method: "POST", token: "tok" },
    );
    expect(typeof proof).toBe("string");
  });

  it("uses existing credential without registration", async () => {
    mockApiFetch.mockResolvedValueOnce({
      options: {
        challenge: "YXV0aC1jaGFsbGVuZ2U",
        rpId: "localhost",
        allowCredentials: [{ id: "Y3JlZC1pZA", type: "public-key" }],
      },
    });

    const createSpy = vi.spyOn(navigator.credentials, "create");
    vi.spyOn(navigator.credentials, "get").mockResolvedValue({
      id: "cred-1",
      rawId: new Uint8Array([8, 9]).buffer,
      type: "public-key",
      response: {
        authenticatorData: new Uint8Array([10]).buffer,
        clientDataJSON: new Uint8Array([11]).buffer,
        signature: new Uint8Array([12]).buffer,
        userHandle: null,
      },
    } as unknown as PublicKeyCredential);

    await getStepUpProof("tok");

    expect(createSpy).not.toHaveBeenCalled();
    expect(mockApiFetch).toHaveBeenCalledTimes(1);
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/webauthn/authenticate/begin",
      { method: "POST", token: "tok" },
    );
  });
});
