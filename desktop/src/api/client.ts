const API_BASE = "http://127.0.0.1:8100";

interface RequestOptions {
  method?: string;
  body?: unknown;
  token?: string;
  timeout?: number;
  headers?: Record<string, string>;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function apiFetch<T>(
  path: string,
  opts: RequestOptions = {},
): Promise<T> {
  const { method = "GET", body, token, timeout = 10_000, headers: extraHeaders } = opts;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeout);

  const headers: Record<string, string> = { ...(extraHeaders ?? {}) };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (body) headers["Content-Type"] = "application/json";

  try {
    const resp = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    if (!resp.ok) {
      const text = await resp.text().catch(() => "");
      throw new ApiError(resp.status, text || resp.statusText);
    }

    const contentType = resp.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      return (await resp.json()) as T;
    }
    return (await resp.text()) as unknown as T;
  } catch (e) {
    // Surface timeout aborts as user-friendly API errors.
    if ((e instanceof DOMException && e.name === "AbortError") || timedOut) {
      throw new ApiError(
        0,
        `Request timed out after ${Math.ceil(timeout / 1000)}s. Please retry.`,
      );
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
