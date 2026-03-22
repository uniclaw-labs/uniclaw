import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  fetchVehicles,
  fetchVehicleStatus,
} from "../api/vehicles";
import type { Vehicle } from "../api/vehicles";
import { useAuthStore } from "../stores/authStore";
import { useSettingsStore } from "../stores/settingsStore";
import { useVehicleNamesStore } from "../stores/vehicleNamesStore";

export function useVehicles() {
  const token = useAuthStore((s) => s.getToken)();
  const pollInterval = useSettingsStore((s) => s.pollInterval);
  const nameOverrides = useVehicleNamesStore((s) => s.nameOverrides);
  const modelOverrides = useVehicleNamesStore((s) => s.modelOverrides);

  const query = useQuery<Vehicle[]>({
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

  const data = useMemo(
    () =>
      query.data?.map((vehicle) => ({
        ...vehicle,
        name: nameOverrides[vehicle.id] ?? vehicle.name,
        model: modelOverrides[vehicle.id] ?? vehicle.model,
      })),
    [query.data, nameOverrides, modelOverrides],
  );

  return { ...query, data };
}

export function useVehicle(id: string) {
  const token = useAuthStore((s) => s.getToken)();
  const pollInterval = useSettingsStore((s) => s.pollInterval);
  const nameOverrides = useVehicleNamesStore((s) => s.nameOverrides);
  const modelOverrides = useVehicleNamesStore((s) => s.modelOverrides);

  const query = useQuery<Vehicle>({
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

  const data = useMemo(() => {
    if (!query.data) return query.data;
    return {
      ...query.data,
      name: nameOverrides[query.data.id] ?? query.data.name,
      model: modelOverrides[query.data.id] ?? query.data.model,
    };
  }, [query.data, nameOverrides, modelOverrides]);

  return { ...query, data };
}
