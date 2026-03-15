import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  dockerCheck,
  dockerStatus,
  dockerStart,
  dockerStop,
  dockerRestart,
  dockerLogs,
} from "../api/docker";

export function useDockerCheck() {
  return useQuery({
    queryKey: ["docker-check"],
    queryFn: dockerCheck,
    staleTime: 60_000,
  });
}

export function useDockerStatus() {
  return useQuery({
    queryKey: ["docker-status"],
    queryFn: dockerStatus,
    refetchInterval: 10_000,
  });
}

export function useDockerStart() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (opts?: {
      services?: string[];
      build?: boolean;
      profiles?: string[];
    }) => dockerStart(opts?.services, opts?.build, opts?.profiles),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["docker-status"] }),
  });
}

export function useDockerStop() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => dockerStop(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["docker-status"] }),
  });
}

export function useDockerRestart() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (service: string) => dockerRestart(service),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["docker-status"] }),
  });
}

export function useDockerLogs(service?: string, lines?: number) {
  return useQuery({
    queryKey: ["docker-logs", service, lines],
    queryFn: () => dockerLogs(service, lines),
    enabled: false, // manual trigger only
  });
}
