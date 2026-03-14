import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { apiFetch, ApiError } from "../client";

describe("apiFetch", () => {
  const originalFetch = globalThis.fetch;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  let mockFetch: any;

  beforeEach(() => {
    mockFetch = vi.fn();
    globalThis.fetch = mockFetch;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("makes a GET request by default", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        headers: { "content-type": "application/json" },
      }),
    );
    const result = await apiFetch<{ ok: boolean }>("/test");
    expect(result).toEqual({ ok: true });
    expect(mockFetch).toHaveBeenCalledWith(
      "http://127.0.0.1:8100/test",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("sends POST with JSON body", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({ id: 1 }), {
        headers: { "content-type": "application/json" },
      }),
    );
    await apiFetch("/items", { method: "POST", body: { name: "test" } });
    const call = mockFetch.mock.calls[0];
    expect(call[1]?.method).toBe("POST");
    expect(call[1]?.body).toBe(JSON.stringify({ name: "test" }));
    expect((call[1]?.headers as Record<string, string>)["Content-Type"]).toBe(
      "application/json",
    );
  });

  it("includes Bearer token header when provided", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({}), {
        headers: { "content-type": "application/json" },
      }),
    );
    await apiFetch("/secure", { token: "my-token" });
    const headers = mockFetch.mock.calls[0][1]?.headers as Record<
      string,
      string
    >;
    expect(headers["Authorization"]).toBe("Bearer my-token");
  });

  it("returns text when content-type is not JSON", async () => {
    mockFetch.mockResolvedValue(
      new Response("plain text", {
        headers: { "content-type": "text/plain" },
      }),
    );
    const result = await apiFetch<string>("/text");
    expect(result).toBe("plain text");
  });

  it("throws ApiError on non-ok response", async () => {
    mockFetch.mockResolvedValue(
      new Response("Not Found", { status: 404, statusText: "Not Found" }),
    );
    await expect(apiFetch("/missing")).rejects.toThrow(ApiError);
  });

  it("throws ApiError with status text when body is empty", async () => {
    mockFetch.mockResolvedValue(
      new Response("", {
        status: 500,
        statusText: "Internal Server Error",
      }),
    );
    await expect(apiFetch("/error")).rejects.toThrow("Internal Server Error");
  });

  it("passes abort signal for timeout", async () => {
    mockFetch.mockResolvedValue(
      new Response(JSON.stringify({}), {
        headers: { "content-type": "application/json" },
      }),
    );
    await apiFetch("/timeout", { timeout: 5000 });
    const signal = mockFetch.mock.calls[0][1]?.signal;
    expect(signal).toBeInstanceOf(AbortSignal);
  });

  it("falls back to statusText when resp.text() throws on error", async () => {
    const fakeResp = {
      ok: false,
      status: 502,
      statusText: "Bad Gateway",
      text: () => Promise.reject(new Error("stream error")),
      headers: new Headers(),
    };
    mockFetch.mockResolvedValue(fakeResp);
    await expect(apiFetch("/broken")).rejects.toThrow("Bad Gateway");
  });

  it("returns text when content-type header is absent", async () => {
    mockFetch.mockResolvedValue(
      new Response("no-type", { headers: {} }),
    );
    const result = await apiFetch<string>("/no-ct");
    expect(result).toBe("no-type");
  });
});
