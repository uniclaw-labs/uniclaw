import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { useVehicles } from "../hooks/useVehicles";
import { useAuthStore } from "../stores/authStore";
import { deleteVehicle } from "../api/vehicles";
import VehicleCard from "../components/VehicleCard";
import { Plus, AlertTriangle, RotateCw } from "lucide-react";
import { load } from "@tauri-apps/plugin-store";
import { invoke } from "@tauri-apps/api/core";

export default function Dashboard() {
  const navigate = useNavigate();
  const token = useAuthStore((s) => s.getToken)();
  const authError = useAuthStore((s) => s.error);
  const { data: vehicles, isLoading, error } = useVehicles();
  const queryClient = useQueryClient();

  // Delete vehicle state
  const [deleteConfirm, setDeleteConfirm] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const handleDelete = async (vehicleId: string) => {
    if (!token) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteVehicle(token, vehicleId);
      queryClient.invalidateQueries({ queryKey: ["vehicles"] });
      setDeleteConfirm(null);
    } catch (e) {
      setDeleteError(String(e));
      queryClient.invalidateQueries({ queryKey: ["vehicles"] });
    } finally {
      setDeleting(false);
    }
  };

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
                    const decryptedSecret = await invoke<string>("decrypt_store_value", { token: clientSecret });
                    useAuthStore.getState().authenticate(clientId, decryptedSecret);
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

      {/* Vehicles */}
      <section>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-semibold">Vehicles</h2>
          <button
            onClick={() => navigate("/setup")}
            className="inline-flex items-center gap-2 rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-brand-dark"
          >
            <Plus className="h-4 w-4" /> Add Vehicle
          </button>
        </div>

        {isLoading && (
          <p className="text-sm text-gray-400">Loading vehicles...</p>
        )}

        {error && (
          <p className="text-sm text-danger">
            Failed to load vehicles: {String(error)}
          </p>
        )}

        {vehicles && vehicles.length === 0 && !isLoading && (
          <p className="text-sm text-gray-500">
            No vehicles found. Click "Add Vehicle" to configure a provider.
          </p>
        )}

        {vehicles && vehicles.length > 0 && (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {vehicles.map((v) => (
              <VehicleCard
                key={v.id}
                vehicle={v}
                onDelete={(id) => setDeleteConfirm(id)}
              />
            ))}
          </div>
        )}
      </section>

      {/* Delete confirmation dialog */}
      {deleteConfirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
          <div className="w-full max-w-sm rounded-xl border border-gray-700 bg-gray-900 p-6 shadow-2xl">
            <h3 className="mb-2 text-lg font-semibold">Delete Vehicle</h3>
            <p className="mb-4 text-sm text-gray-400">
              Are you sure you want to remove this vehicle? It will reappear on next provider sync.
            </p>
            {deleteError && (
              <p className="mb-4 text-sm text-danger">{deleteError}</p>
            )}
            <div className="flex items-center justify-end gap-3">
              <button
                onClick={() => {
                  setDeleteConfirm(null);
                  setDeleteError(null);
                }}
                className="rounded-lg px-4 py-2 text-sm text-gray-400 hover:text-gray-200"
              >
                Cancel
              </button>
              <button
                onClick={() => handleDelete(deleteConfirm)}
                disabled={deleting}
                className="rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-red-700 disabled:opacity-50"
              >
                {deleting ? "Deleting..." : "Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
