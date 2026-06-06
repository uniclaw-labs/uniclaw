import { describe, it, expect, vi, beforeEach } from "vitest";
import { apiFetch, ApiError } from "../client";

// Mock the Tauri core module so tests run in jsdom without a Tauri context.
vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
}));

import { invoke } from "@tauri-apps/api/core";
const mockInvoke = vi.mocked(invoke);

// Shorthand: build the ApiResponse shape Rust returns.
const ok = (body: unknown) => ({ status: 200, body: JSON.stringify(body) });
const err = (status: number, body: unknown) => ({
  status,
  body: JSON.stringify(body),
});

describe("apiFetch", () => {
  beforeEach(() => {
    mockInvoke.mockReset();
  });

  it("makes a GET request by default", async () => {
    mockInvoke.mockResolvedValue(ok({ ok: true }));
    const result = await apiFetch<{ ok: boolean }>("/test");
    expect(result).toEqual({ ok: true });
    expect(mockInvoke).toHaveBeenCalledWith(
      "api_request",
      expect.objectContaining({ method: "GET", path: "/test" }),
    );
  });

  it("sends POST with JSON body", async () => {
    mockInvoke.mockResolvedValue(ok({ id: 1 }));
    await apiFetch("/items", { method: "POST", body: { name: "test" } });
    const args = mockInvoke.mock.calls[0][1] as Record<string, unknown>;
    expect(args.method).toBe("POST");
    expect(args.body).toBe(JSON.stringify({ name: "test" }));
  });

  it("includes Bearer token when provided", async () => {
    mockInvoke.mockResolvedValue(ok({}));
    await apiFetch("/secure", { token: "my-token" });
    const args = mockInvoke.mock.calls[0][1] as Record<string, unknown>;
    expect(args.token).toBe("my-token");
  });

  it("returns parsed JSON on 2xx", async () => {
    mockInvoke.mockResolvedValue(ok({ value: 42 }));
    const result = await apiFetch<{ value: number }>("/data");
    expect(result).toEqual({ value: 42 });
  });

  it("returns raw body string when not valid JSON", async () => {
    mockInvoke.mockResolvedValue({ status: 200, body: "plain text" });
    const result = await apiFetch<string>("/text");
    expect(result).toBe("plain text");
  });

  it("throws ApiError on non-2xx response", async () => {
    mockInvoke.mockResolvedValue(err(404, { detail: "Not Found" }));
    await expect(apiFetch("/missing")).rejects.toThrow(ApiError);
  });

  it("surfaces detail field from error body", async () => {
    mockInvoke.mockResolvedValue(err(403, { detail: "Insufficient scope" }));
    const caught = await apiFetch("/forbidden").catch((x: unknown) => x);
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).message).toBe("Insufficient scope");
    expect((caught as ApiError).status).toBe(403);
  });

  it("surfaces message field when detail is absent", async () => {
    mockInvoke.mockResolvedValue(err(400, { message: "bad input" }));
    await expect(apiFetch("/bad")).rejects.toThrow("bad input");
  });

  it("throws ApiError wrapping invoke error string", async () => {
    mockInvoke.mockRejectedValue("connection refused");
    const e = await apiFetch("/fail").catch((x: unknown) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(0);
    expect((e as ApiError).message).toContain("connection refused");
  });

  it("passes extra headers as pairs", async () => {
    mockInvoke.mockResolvedValue(ok({}));
    await apiFetch("/h", { headers: { "X-Confirm-Token": "tok" } });
    const args = mockInvoke.mock.calls[0][1] as Record<string, unknown>;
    expect(args.headers).toEqual([["X-Confirm-Token", "tok"]]);
  });
});
