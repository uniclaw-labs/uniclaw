import { useVehicles } from "../hooks/useVehicles";
import { useDockerStatus, useDockerStart, useDockerStop } from "../hooks/useDocker";
import { useAuthStore } from "../stores/authStore";
import VehicleCard from "../components/VehicleCard";
import { Play, Square, RefreshCw, AlertTriangle, RotateCw } from "lucide-react";
import { load } from "@tauri-apps/plugin-store";

export default function Dashboard() {
  const token = useAuthStore((s) => s.getToken)();
  const authError = useAuthStore((s) => s.error);
  const { data: vehicles, isLoading, error } = useVehicles();
  const docker = useDockerStatus();
  const start = useDockerStart();
  const stop = useDockerStop();

  const services = docker.data?.services ?? [];
  const running = services.filter((s) => s.status === "running");

  return (
    <div className="space-y-8">
      {/* Auth warning */}
      {!token && (
        <div className="flex items-start gap-3 rounded-lg border border-yellow-800 bg-yellow-950 px-4 py-3 text-sm text-yellow-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="flex-1">
            <p className="font-medium">Not authenticated</p>
            <p className="text-yellow-400">
              {authError
                ? `Auth error: ${authError}`
                : "No API token available. Re-run setup or restart services."}
            </p>
          </div>
          {authError && (
            <button
              onClick={async () => {
                try {
                  const store = await load("app-state.json");
                  const clientId = await store.get<string>("oauth_client_id");
                  const clientSecret = await store.get<string>("oauth_client_secret");
                  if (clientId && clientSecret) {
                    useAuthStore.getState().authenticate(clientId, clientSecret);
                  }
                } catch {
                  // ignore
                }
              }}
              className="shrink-0 rounded-md border border-yellow-700 px-2.5 py-1 text-xs font-medium text-yellow-300 transition-colors hover:bg-yellow-900"
            >
              <RotateCw className="mr-1 inline h-3 w-3" />
              Retry
            </button>
          )}
        </div>
      )}

      {/* Service controls */}
      <section>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Services</h2>
          <div className="flex items-center gap-2">
            <button
              onClick={() => start.mutate(undefined)}
              disabled={start.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              Start
            </button>
            <button
              onClick={() => stop.mutate()}
              disabled={stop.isPending}
              className="inline-flex items-center gap-2 rounded-lg border border-gray-600 px-3 py-1.5 text-sm font-medium text-gray-300 transition-colors hover:bg-gray-800 disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              Stop
            </button>
          </div>
        </div>

        {services.length > 0 && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {services.map((svc) => (
              <div
                key={svc.name}
                className="flex items-center gap-2 rounded-lg border border-gray-800 bg-gray-900 px-3 py-2"
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    svc.status === "running"
                      ? svc.health === "healthy"
                        ? "bg-success"
                        : "bg-warning"
                      : "bg-danger"
                  }`}
                />
                <span className="truncate text-sm">{svc.name}</span>
              </div>
            ))}
          </div>
        )}

        {services.length === 0 && !docker.isLoading && (
          <p className="text-sm text-gray-500">
            No Docker services detected. Click Start to launch.
          </p>
        )}
      </section>

      {/* Vehicles */}
      <section>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Vehicles</h2>
          {running.length > 0 && (
            <span className="text-xs text-gray-500">
              <RefreshCw className="mr-1 inline h-3 w-3" />
              Auto-refreshing
            </span>
          )}
        </div>

        {isLoading && (
          <p className="text-sm text-gray-400">Loading vehicles...</p>
        )}

        {error && (
          <p className="text-sm text-danger">
            Failed to load vehicles: {String(error)}
          </p>
        )}

        {vehicles && vehicles.length === 0 && (
          <p className="text-sm text-gray-500">
            No vehicles found. Configure a provider first.
          </p>
        )}

        {vehicles && vehicles.length > 0 && (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {vehicles.map((v) => (
              <VehicleCard key={v.id} vehicle={v} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
