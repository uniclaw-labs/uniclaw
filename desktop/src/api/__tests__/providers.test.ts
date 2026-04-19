import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  fetchProviders,
  fetchProviderAuthStatus,
  triggerProviderLogin,
  submitProviderOtp,
} from "../providers";
import * as client from "../client";

vi.mock("../client", () => ({
  apiFetch: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

const mockApiFetch = vi.mocked(client.apiFetch);

describe("providers API", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
  });

  it("fetchProviders calls /providers with token", async () => {
    mockApiFetch.mockResolvedValue({
      providers: [{ id: "p1", type: "kia", authenticated: true }],
    });
    const result = await fetchProviders("tok");
    expect(mockApiFetch).toHaveBeenCalledWith("/providers", { token: "tok" });
    expect(result).toHaveLength(1);
    expect(result[0].id).toBe("p1");
  });

  it("fetchProviderAuthStatus calls correct endpoint", async () => {
    mockApiFetch.mockResolvedValue({ authenticated: true, otp_pending: false });
    await fetchProviderAuthStatus("tok", "p1");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/providers/p1/auth/status",
      { token: "tok" },
    );
  });

  it("triggerProviderLogin uses 90s timeout", async () => {
    mockApiFetch.mockResolvedValue({ status: "otp_pending" });
    await triggerProviderLogin("tok", "p1");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/providers/p1/auth/login",
      { method: "POST", token: "tok", timeout: 90_000 },
    );
  });

  it("submitProviderOtp sends code in body with 45s timeout", async () => {
    mockApiFetch.mockResolvedValue({ status: "authenticated" });
    await submitProviderOtp("tok", "p1", "123456");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/providers/p1/auth/otp",
      { method: "POST", token: "tok", body: { code: "123456" }, timeout: 45_000 },
    );
  });

  it("fetchProviderAuthStatus URL-encodes provider ID", async () => {
    mockApiFetch.mockResolvedValue({ authenticated: false });
    await fetchProviderAuthStatus("tok", "id/special");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/providers/id%2Fspecial/auth/status",
      expect.any(Object),
    );
  });
});
