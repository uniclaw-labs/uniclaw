import { useEffect, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { homeDir } from "@tauri-apps/api/path";
import { load } from "@tauri-apps/plugin-store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useDockerStatus, useDockerStart, useDockerStop } from "../hooks/useDocker";
import { getComposePath, setProjectDir } from "../api/docker";
import { Play, Square, AlertTriangle, RefreshCw, FolderOpen } from "lucide-react";

type ServiceStatus = { name: string; status: string; health: string };

export default function Services() {
  const queryClient = useQueryClient();
  const [deployMode, setDeployMode] = useState<"docker" | "local">("docker");
  const [installDir, setInstallDir] = useState("");

  useEffect(() => {
    (async () => {
      try {
        const store = await load("app-state.json");
        const mode = await store.get<string>("deploy_mode");
        const dir = await store.get<string>("install_dir");
        if (mode === "local") setDeployMode("local");
        if (dir && dir.trim().length > 0) {
          setInstallDir(dir);
        } else {
          setInstallDir(`${await homeDir()}/uniclaw-local`);
        }
      } catch {
        // Keep defaults if state is unavailable
      }
    })();
  }, []);

  const docker = useDockerStatus();
  const start = useDockerStart();
  const stop = useDockerStop();

  const local = useQuery<{ services: ServiceStatus[]; error?: string }>({
    queryKey: ["local-status", installDir],
    queryFn: () => invoke("local_status", { installDir }),
    enabled: deployMode === "local" && !!installDir,
    refetchInterval: 10_000,
  });

  const localStart = useMutation({
    mutationFn: () => invoke("local_start", { installDir }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["local-status", installDir] });
    },
  });

  const localStop = useMutation({
    mutationFn: () => invoke("local_stop", { installDir }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["local-status", installDir] });
    },
  });

  const services = deployMode === "local" ? local.data?.services ?? [] : docker.data?.services ?? [];
  const backendError = deployMode === "local" ? local.data?.error : docker.data?.error;
  const queryError = deployMode === "local" ? local.error : docker.error;
  const isLoading = deployMode === "local" ? local.isLoading : docker.isLoading;
  const isFetching = deployMode === "local" ? local.isFetching : docker.isFetching;

  const [dirInput, setDirInput] = useState("");
  const [showDirConfig, setShowDirConfig] = useState(false);
  const [dirError, setDirError] = useState<string | null>(null);
  const [currentPath, setCurrentPath] = useState<string | null>(null);

  const handleShowConfig = async () => {
    try {
      const path = await getComposePath();
      setCurrentPath(path);
      setDirInput(path);
    } catch {
      setCurrentPath(null);
    }
    setShowDirConfig(true);
  };

  const handleSetDir = async () => {
    setDirError(null);
    try {
      await setProjectDir(dirInput.trim());
      setShowDirConfig(false);
      if (deployMode === "local") {
        local.refetch();
      } else {
        docker.refetch();
      }
    } catch (e) {
      setDirError(String(e));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Services</h1>
        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              if (deployMode === "local") {
                local.refetch();
              } else {
                docker.refetch();
              }
            }}
            disabled={isFetching}
            className="inline-flex items-center gap-2 rounded-lg border border-gray-700 px-3 py-1.5 text-sm font-medium text-gray-300 transition-colors hover:bg-gray-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            onClick={() => {
              if (deployMode === "local") {
                localStart.mutate();
              } else {
                start.mutate(undefined);
              }
            }}
            disabled={deployMode === "local" ? localStart.isPending : start.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-brand-dark disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            Start All
          </button>
          <button
            onClick={() => {
              if (deployMode === "local") {
                localStop.mutate();
              } else {
                stop.mutate();
              }
            }}
            disabled={deployMode === "local" ? localStop.isPending : stop.isPending}
            className="inline-flex items-center gap-2 rounded-lg border border-gray-600 px-3 py-1.5 text-sm font-medium text-gray-300 transition-colors hover:bg-gray-800 disabled:opacity-50"
          >
            <Square className="h-3.5 w-3.5" />
            Stop All
          </button>
        </div>
      </div>

      {isLoading && (
        <p className="text-sm text-gray-400">Loading services...</p>
      )}

      {(queryError || backendError) && (
        <div className="flex items-start gap-3 rounded-lg border border-red-800 bg-red-950 px-4 py-3 text-sm text-red-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="flex-1">
            <p className="font-medium">Failed to load services</p>
            <p className="text-red-400">
              {queryError ? String(queryError) : backendError}
            </p>
            {deployMode !== "local" && (
              <button
                onClick={handleShowConfig}
                className="mt-2 inline-flex items-center gap-1.5 text-xs font-medium text-red-300 underline hover:text-red-200"
              >
                <FolderOpen className="h-3 w-3" />
                Set project directory
              </button>
            )}
          </div>
        </div>
      )}

      {showDirConfig && (
        <div className="rounded-lg border border-gray-700 bg-gray-900 p-4">
          <h3 className="mb-2 text-sm font-semibold">Project Directory</h3>
          {currentPath && (
            <p className="mb-2 text-xs text-gray-500">Current: {currentPath}</p>
          )}
          <p className="mb-3 text-xs text-gray-400">
            Set the path to the directory containing docker-compose.yml
          </p>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={dirInput}
              onChange={(e) => setDirInput(e.target.value)}
              placeholder="/path/to/uniclaw"
              className="flex-1 rounded-lg border border-gray-700 bg-gray-800 px-3 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-brand focus:outline-none"
            />
            <button
              onClick={handleSetDir}
              className="rounded-lg bg-brand px-3 py-1.5 text-sm font-medium text-white transition-colors hover:bg-brand-dark"
            >
              Save
            </button>
            <button
              onClick={() => setShowDirConfig(false)}
              className="rounded-lg px-3 py-1.5 text-sm text-gray-400 hover:text-gray-200"
            >
              Cancel
            </button>
          </div>
          {dirError && (
            <p className="mt-2 text-xs text-danger">{dirError}</p>
          )}
        </div>
      )}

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

      {services.length === 0 && !isLoading && !queryError && !backendError && (
        <p className="text-sm text-gray-500">
          {deployMode === "local"
            ? "No local services detected. Click Start All to launch."
            : "No Docker services detected. Click Start All to launch."}
        </p>
      )}
    </div>
  );
}
