import { invoke } from "@tauri-apps/api/core";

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

interface ApiResponse {
  status: number;
  body: string;
}

/**
 * Route all vehicle-service calls through the Rust `api_request` Tauri command
 * so the mTLS client certificate is presented automatically.  WKWebView's
 * native `fetch()` cannot present client certificates, so this indirection is
 * required when mTLS is active (default in Docker mode).
 */
export async function apiFetch<T>(
  path: string,
  opts: RequestOptions = {},
): Promise<T> {
  const { method = "GET", body, token, headers: extraHeaders } = opts;

  // Convert headers object to the Vec<(String, String)> expected by Rust.
  const headerPairs: [string, string][] = Object.entries(extraHeaders ?? {});

  let result: ApiResponse;
  try {
    result = await invoke<ApiResponse>("api_request", {
      method,
      path,
      token: token ?? null,
      body: body !== undefined ? JSON.stringify(body) : null,
      headers: headerPairs.length > 0 ? headerPairs : null,
    });
  } catch (e) {
    throw new ApiError(0, `Request failed: ${String(e)}`);
  }

  if (result.status >= 200 && result.status < 300) {
    if (!result.body) return undefined as unknown as T;
    try {
      return JSON.parse(result.body) as T;
    } catch {
      return result.body as unknown as T;
    }
  }

  // Surface a structured error matching what the old fetch()-based path threw.
  let errMsg = `HTTP ${result.status}`;
  try {
    const parsed = JSON.parse(result.body) as Record<string, unknown>;
    errMsg =
      (parsed.detail as string) ??
      (parsed.message as string) ??
      (parsed.error as string) ??
      errMsg;
  } catch {
    /* body is not JSON — use the raw text */
    if (result.body) errMsg = result.body;
  }
  throw new ApiError(result.status, errMsg);
}
