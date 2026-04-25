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
    { method: "POST", token, timeout: 90_000 },
  );
}

export function submitProviderOtp(
  token: string,
  providerId: string,
  code: string,
): Promise<OtpResult> {
  return apiFetch<OtpResult>(
    `/providers/${encodeURIComponent(providerId)}/auth/otp`,
    { method: "POST", token, body: { code }, timeout: 45_000 },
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
  authorization_url?: string;
}

export function authenticateTeslaPersonal(
  token: string,
  callbackUrl?: string,
  forceOAuth = false,
): Promise<AuthenticationResult> {
  const body: Record<string, unknown> = {};
  if (callbackUrl) body.callback_url = callbackUrl;
  if (forceOAuth) body.force_oauth = true;

  return apiFetch<AuthenticationResult>(
    "/providers/tesla_personal/auth/authenticate",
    {
      method: "POST",
      token,
      body: Object.keys(body).length ? body : undefined,
      timeout: 60_000,
    },
  );
}

export interface TeslaFleetRegistrationResult {
  status: string;
  region: string;
  message: string;
  has_access_token: boolean;
}

/** Run the Fleet API partner registration flow (register_app.py logic). */
export function registerTeslaFleetApp(
  token: string,
): Promise<TeslaFleetRegistrationResult> {
  return apiFetch<TeslaFleetRegistrationResult>(
    "/providers/tesla_fleet/auth/register",
    { method: "POST", token, timeout: 30_000 },
  );
}

export interface TeslaFleetOAuthUrlResult {
  authorization_url: string;
  redirect_uri: string;
  state: string;
}

/** Get a Tesla OAuth2 authorization URL for the Fleet API authorization_code flow. */
export function getTeslaFleetOAuthUrl(
  token: string,
): Promise<TeslaFleetOAuthUrlResult> {
  return apiFetch<TeslaFleetOAuthUrlResult>(
    "/providers/tesla_fleet/auth/oauth/url",
    { token },
  );
}

export interface TeslaFleetCallbackResult {
  status: string;
  message: string;
  provider_id: string;
  access_token: string;
  refresh_token: string;
}

/** Submit the callback URL from the Tesla Fleet OAuth window to exchange the code. */
export function submitTeslaFleetCallback(
  token: string,
  callbackUrl: string,
): Promise<TeslaFleetCallbackResult> {
  return apiFetch<TeslaFleetCallbackResult>(
    "/providers/tesla_fleet/auth/oauth/callback",
    { method: "POST", token, body: { callback_url: callbackUrl }, timeout: 30_000 },
  );
}
