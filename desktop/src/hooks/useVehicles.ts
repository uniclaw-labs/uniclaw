import { useQuery } from "@tanstack/react-query";
import {
  fetchVehicles,
  fetchVehicleStatus,
} from "../api/vehicles";
import type { Vehicle } from "../api/vehicles";
import { useAuthStore } from "../stores/authStore";
import { useSettingsStore } from "../stores/settingsStore";

export function useVehicles() {
  const token = useAuthStore((s) => s.getToken)();
  const pollInterval = useSettingsStore((s) => s.pollInterval);

  return useQuery<Vehicle[]>({
    queryKey: ["vehicles"],
    queryFn: async () => {
      const summaries = await fetchVehicles(token!);
      // Fetch status for each vehicle in parallel
      const vehicles = await Promise.all(
        summaries.map(async (s) => {
          try {
            const status = await fetchVehicleStatus(token!, s.id);
            return { ...s, status };
          } catch {
            return { ...s, status: null };
          }
        }),
      );
      return vehicles;
    },
    enabled: !!token,
    refetchInterval: pollInterval,
  });
}

export function useVehicle(id: string) {
  const token = useAuthStore((s) => s.getToken)();
  const pollInterval = useSettingsStore((s) => s.pollInterval);

  return useQuery<Vehicle>({
    queryKey: ["vehicle", id],
    queryFn: async () => {
      const summaries = await fetchVehicles(token!);
      const summary = summaries.find((s) => s.id === id);
      if (!summary) throw new Error("Vehicle not found");
      const status = await fetchVehicleStatus(token!, id);
      return { ...summary, status };
    },
    enabled: !!token && !!id,
    refetchInterval: pollInterval,
  });
}
