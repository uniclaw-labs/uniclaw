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
  error?: string;
}

export const dockerCheck = () => invoke<DockerInfo>("docker_check");

export const dockerStatus = () => invoke<DockerStatus>("docker_status");

export const dockerStart = (
  services?: string[],
  build?: boolean,
  profiles?: string[],
) => invoke<void>("docker_start", { services, build, profiles });

export const dockerStop = () => invoke<void>("docker_stop");

export const dockerRestart = (service: string) =>
  invoke<void>("docker_restart", { service });

export const dockerLogs = (service?: string, lines?: number) =>
  invoke<string>("docker_logs", { service, lines });

export interface AiModel {
  id: string;
  display_name: string;
}

export const fetchProviderModels = (provider: string, apiKey: string) =>
  invoke<AiModel[]>("fetch_provider_models", { provider, apiKey });

export const getComposePath = () => invoke<string>("get_compose_path");

export const setProjectDir = (path: string) =>
  invoke<void>("set_project_dir", { path });
