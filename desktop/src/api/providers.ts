import { apiFetch } from "./client";

export interface Provider {
  id: string;
  type: string;
  authenticated: boolean;
  otp_pending: boolean;
  vehicle_count: number;
}

export interface AuthStatus {
  authenticated: boolean;
  otp_pending: boolean;
  otp_destination: string | null;
  login_error: string | null;
}

export interface LoginResult {
  status: "authenticated" | "otp_pending";
  otp_destination?: string;
  message?: string;
}

export interface OtpResult {
  status: "authenticated" | "processing";
  message?: string;
}

export async function fetchProviders(token: string): Promise<Provider[]> {
  const resp = await apiFetch<{ providers: Provider[] }>("/providers", { token });
  return resp.providers;
}

export function fetchProviderAuthStatus(
  token: string,
  providerId: string,
): Promise<AuthStatus> {
  return apiFetch<AuthStatus>(
    `/providers/${encodeURIComponent(providerId)}/auth/status`,
    { token },
  );
}

export function triggerProviderLogin(
  token: string,
  providerId: string,
): Promise<LoginResult> {
  return apiFetch<LoginResult>(
    `/providers/${encodeURIComponent(providerId)}/auth/login`,
    { method: "POST", token, timeout: 30_000 },
  );
}

export function submitProviderOtp(
  token: string,
  providerId: string,
  code: string,
): Promise<OtpResult> {
  return apiFetch<OtpResult>(
    `/providers/${encodeURIComponent(providerId)}/auth/otp`,
    { method: "POST", token, body: { code }, timeout: 15_000 },
  );
}

export interface RegistrationResult {
  status: "authenticated" | string;
  provider_id: string;
  message?: string;
}

export function registerProvider(
  token: string,
  providerType: string,
  credentials: Record<string, string>,
): Promise<RegistrationResult> {
  return apiFetch<RegistrationResult>(
    "/providers/register",
    { method: "POST", token, body: { provider_type: providerType, credentials }, timeout: 30_000 },
  );
}

export interface AuthenticationResult {
  status: string;
  message: string;
  provider_id?: string;
}

export function authenticateTeslaPersonal(token: string): Promise<AuthenticationResult> {
  return apiFetch<AuthenticationResult>(
    "/providers/tesla_personal/auth/authenticate",
    { method: "POST", token, timeout: 60_000 },
  );
}
