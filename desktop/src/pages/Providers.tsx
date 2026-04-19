import { useState, useEffect } from "react";
import { useAuthStore } from "../stores/authStore";
import {
  fetchProviderAuthStatus,
  fetchProviders,
  submitProviderOtp,
  triggerProviderLogin,
  type Provider,
} from "../api/providers";
import { authenticateTeslaPersonalAutomated } from "../utils/teslaOAuth";

export default function Providers() {
  const auth = useAuthStore();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [authenticating, setAuthenticating] = useState<string | null>(null);
  const [otpProviderId, setOtpProviderId] = useState<string | null>(null);
  const [otpDestination, setOtpDestination] = useState<string | null>(null);
  const [otpCode, setOtpCode] = useState("");
  const [otpSubmitting, setOtpSubmitting] = useState(false);
  const [otpMessage, setOtpMessage] = useState<string | null>(null);

  useEffect(() => {
    loadProviders();
  }, []);

  async function ensureToken(): Promise<string | null> {
    const current = useAuthStore.getState().getToken();
    if (current) return current;

    const refreshed = await useAuthStore.getState().refreshFromStoredCredentials();
    if (!refreshed) return null;
    return useAuthStore.getState().getToken();
  }

  async function loadProviders() {
    try {
      setLoading(true);
      const token = await ensureToken();
      if (!token) {
        setError("Not authenticated — please restart setup or retry from dashboard");
        setProviders([]);
        return;
      }
      const data = await fetchProviders(token);
      setProviders(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load providers");
    } finally {
      setLoading(false);
    }
  }

  async function handleTeslaAuth(forceOAuth = false) {
    try {
      setAuthenticating("tesla_personal");
      setError(null);
      if (!auth.token) {
        setError("Not authenticated — please restart the app and try again");
        return;
      }
      await authenticateTeslaPersonalAutomated(auth.token, forceOAuth);

      // Reload providers to show updated status
      await loadProviders();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Tesla authentication failed");
    } finally {
      setAuthenticating(null);
    }
  }

  function beginOtpEntry(providerId: string, destination?: string | null) {
    setOtpProviderId(providerId);
    setOtpDestination(destination ?? null);
    setOtpCode("");
    setOtpMessage(null);
  }

  async function submitOtpInline(providerId: string) {
    const token = await ensureToken();
    if (!token) {
      setError("Not authenticated — please restart the app and try again");
      return;
    }

    const trimmed = otpCode.trim();
    if (!trimmed) {
      setOtpMessage("Enter the OTP code before submitting.");
      return;
    }

    setOtpSubmitting(true);
    setOtpMessage(null);
    try {
      const otpResult = await submitProviderOtp(token, providerId, trimmed);
      if (otpResult.status === "authenticated") {
        setOtpProviderId(null);
        setOtpDestination(null);
        setOtpCode("");
        await loadProviders();
        return;
      }

      // The backend may still be processing OTP verification, so poll briefly.
      for (let i = 0; i < 6; i++) {
        await new Promise((r) => setTimeout(r, 2000));
        const status = await fetchProviderAuthStatus(token, providerId);
        if (status.authenticated) {
          setOtpProviderId(null);
          setOtpDestination(null);
          setOtpCode("");
          await loadProviders();
          return;
        }
      }

      setOtpMessage("OTP submitted, but authentication is still processing. Please refresh shortly.");
    } catch (e) {
      setOtpMessage(e instanceof Error ? e.message : "OTP submission failed");
    } finally {
      setOtpSubmitting(false);
    }
  }

  async function resendOtp(providerId: string) {
    const token = await ensureToken();
    if (!token) {
      setError("Not authenticated - please restart the app and try again");
      return;
    }

    setOtpSubmitting(true);
    setOtpMessage(null);
    try {
      const loginResult = await triggerProviderLogin(token, providerId);
      if (loginResult.status === "authenticated") {
        setOtpProviderId(null);
        setOtpDestination(null);
        setOtpCode("");
        await loadProviders();
        return;
      }

      beginOtpEntry(providerId, loginResult.otp_destination || null);
      setOtpMessage(
        `A new OTP was sent${loginResult.otp_destination ? ` via ${loginResult.otp_destination}` : ""}.`,
      );
      await loadProviders();
    } catch (e) {
      setOtpMessage(e instanceof Error ? e.message : "Failed to resend OTP");
    } finally {
      setOtpSubmitting(false);
    }
  }

  async function handleProviderAuth(provider: Provider) {
    try {
      setAuthenticating(provider.id);
      setError(null);

      const token = await ensureToken();
      if (!token) {
        setError("Not authenticated — please restart the app and try again");
        return;
      }

      if (provider.id === "tesla_personal") {
        await handleTeslaAuth(true);
        return;
      }

      if (provider.otp_pending) {
        const status = await fetchProviderAuthStatus(token, provider.id);
        beginOtpEntry(provider.id, status.otp_destination);
        return;
      }

      const loginResult = await triggerProviderLogin(token, provider.id);
      if (loginResult.status === "authenticated") {
        await loadProviders();
        return;
      }

      if (loginResult.status === "otp_pending") {
        beginOtpEntry(provider.id, loginResult.otp_destination || null);
        return;
      }

      setError(loginResult.message || `Authentication failed for ${provider.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Provider authentication failed");
    } finally {
      setAuthenticating(null);
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Vehicle Providers</h1>

      {error && (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-400">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-center text-gray-400">Loading providers...</div>
      ) : providers.length === 0 ? (
        <div className="text-center text-gray-400">No providers configured</div>
      ) : (
        <div className="space-y-4">
          {providers.map((provider) => (
            <div
              key={provider.id}
              className="rounded-lg border border-gray-700 bg-gray-800/50 p-4"
            >
              <div className="flex items-center justify-between">
                <div className="flex-1">
                  <h3 className="font-medium text-gray-200">
                    {provider.id.replace(/_/g, " ").toUpperCase()}
                  </h3>
                  <div className="mt-2 flex gap-4 text-sm text-gray-400">
                    <span>
                      Status:{" "}
                      <span
                        className={
                          provider.authenticated
                            ? "text-green-400"
                            : "text-yellow-400"
                        }
                      >
                        {provider.authenticated ? "Authenticated" : "Pending"}
                      </span>
                    </span>
                    <span>
                      Vehicles:{" "}
                      <span className="text-gray-300">
                        {provider.vehicle_count}
                      </span>
                    </span>
                  </div>
                </div>

                {/* Provider auth actions */}
                {(provider.id === "tesla_personal" || !provider.authenticated || provider.otp_pending) && (
                  <button
                    onClick={() => handleProviderAuth(provider)}
                    disabled={authenticating === provider.id || otpSubmitting}
                    className="ml-4 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {authenticating === provider.id
                      ? "Authenticating..."
                      : provider.otp_pending
                        ? "Submit OTP"
                        : provider.authenticated
                          ? "Re-authenticate"
                          : "Authenticate"}
                  </button>
                )}
              </div>

              {otpProviderId === provider.id && (
                <div className="mt-4 rounded-lg border border-blue-500/30 bg-blue-500/10 p-3">
                  <div className="text-sm text-blue-200">
                    Enter OTP for {provider.id.replace(/_/g, " ").toUpperCase()}
                    {otpDestination ? ` (${otpDestination})` : ""}
                  </div>
                  <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                    <input
                      type="text"
                      inputMode="numeric"
                      value={otpCode}
                      onChange={(e) => setOtpCode(e.target.value)}
                      placeholder="Enter OTP code"
                      className="flex-1 rounded-lg border border-gray-600 bg-gray-900 px-3 py-2 text-sm text-gray-200 placeholder:text-gray-500 focus:border-blue-500 focus:outline-none"
                    />
                    <button
                      onClick={() => submitOtpInline(provider.id)}
                      disabled={otpSubmitting}
                      className="rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
                    >
                      {otpSubmitting ? "Submitting..." : "Submit OTP"}
                    </button>
                    <button
                      onClick={() => resendOtp(provider.id)}
                      disabled={otpSubmitting}
                      className="rounded-lg border border-gray-600 px-4 py-2 text-sm font-medium text-gray-200 hover:bg-gray-700 disabled:opacity-50"
                    >
                      Resend OTP
                    </button>
                  </div>
                  {otpMessage && <div className="mt-2 text-xs text-yellow-300">{otpMessage}</div>}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="rounded-lg bg-gray-800/30 p-4 text-sm text-gray-400">
        <p>
          <strong>Tip:</strong> Tesla Personal Account requires browser-based
          OAuth2 authentication. Click the Authenticate button to complete
          setup.
        </p>
      </div>
    </div>
  );
}
