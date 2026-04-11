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
import { ApiError } from "../api/client";

export function useVehicles() {
  const token = useAuthStore((s) => s.getToken)();
  const pollInterval = useSettingsStore((s) => s.pollInterval);
  const nameOverrides = useVehicleNamesStore((s) => s.nameOverrides);
  const modelOverrides = useVehicleNamesStore((s) => s.modelOverrides);

  const query = useQuery<Vehicle[]>({
    queryKey: ["vehicles"],
    queryFn: async () => {
      const fetchWithToken = async (authToken: string) => {
        const summaries = await fetchVehicles(authToken);
        // Fetch status for each vehicle in parallel
        const vehicles = await Promise.all(
          summaries.map(async (s) => {
            try {
              const status = await fetchVehicleStatus(authToken, s.id);
              return { ...s, status };
            } catch {
              return { ...s, status: null };
            }
          }),
        );
        return vehicles;
      };

      try {
        return await fetchWithToken(token!);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          const ok = await useAuthStore.getState().refreshFromStoredCredentials();
          const newToken = useAuthStore.getState().getToken();
          if (ok && newToken) {
            return await fetchWithToken(newToken);
          }
        }
        throw e;
      }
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
      const fetchWithToken = async (authToken: string) => {
        const summaries = await fetchVehicles(authToken);
        const summary = summaries.find((s) => s.id === id);
        if (!summary) throw new Error("Vehicle not found");
        const status = await fetchVehicleStatus(authToken, id);
        return { ...summary, status };
      };

      try {
        return await fetchWithToken(token!);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          const ok = await useAuthStore.getState().refreshFromStoredCredentials();
          const newToken = useAuthStore.getState().getToken();
          if (ok && newToken) {
            return await fetchWithToken(newToken);
          }
        }
        throw e;
      }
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
