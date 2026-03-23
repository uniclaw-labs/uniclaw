import { useState, useEffect } from "react";
import { useAuthStore } from "../stores/authStore";
import { fetchProviders, type Provider } from "../api/providers";
import { authenticateTeslaPersonalAutomated } from "../utils/teslaOAuth";

export default function Providers() {
  const auth = useAuthStore();
  const [providers, setProviders] = useState<Provider[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [authenticating, setAuthenticating] = useState<string | null>(null);

  useEffect(() => {
    loadProviders();
  }, []);

  async function loadProviders() {
    try {
      setLoading(true);
      const data = await fetchProviders(auth.token || "");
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

                {/* Tesla Personal Auth Button */}
                {provider.id === "tesla_personal" && (
                  <button
                    onClick={() => handleTeslaAuth(true)}
                    disabled={authenticating === "tesla_personal"}
                    className="ml-4 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {authenticating === "tesla_personal"
                      ? "Authenticating..."
                      : provider.authenticated
                        ? "Re-authenticate"
                        : "Authenticate"}
                  </button>
                )}
              </div>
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
