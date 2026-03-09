import { invoke } from "@tauri-apps/api/core";

export interface DockerInfo {
  docker_running: boolean;
  compose_available: boolean;
  compose_version: string;
}

export interface ServiceStatus {
  name: string;
  status: string;
  health: string;
}

export interface DockerStatus {
  services: ServiceStatus[];
  compose_available: boolean;
}

export const dockerCheck = () => invoke<DockerInfo>("docker_check");

export const dockerStatus = () => invoke<DockerStatus>("docker_status");

export const dockerStart = (services?: string[], build?: boolean) =>
  invoke<void>("docker_start", { services, build });

export const dockerStop = () => invoke<void>("docker_stop");

export const dockerRestart = (service: string) =>
  invoke<void>("docker_restart", { service });

export const dockerLogs = (service?: string, lines?: number) =>
  invoke<string>("docker_logs", { service, lines });
