import { useState, useEffect } from "react";
import { invoke } from "@tauri-apps/api/core";
import { useSettingsStore } from "../stores/settingsStore";

export default function Settings() {
  const settings = useSettingsStore();
  const [composePath, setComposePath] = useState(settings.composePath);

  useEffect(() => {
    invoke<string>("get_compose_path").then((p) => {
      setComposePath(p);
      settings.setComposePath(p);
    });
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Settings</h1>

      <div className="max-w-md space-y-6">
        {/* Polling interval */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-300">
            Polling interval
          </label>
          <select
            value={settings.pollInterval}
            onChange={(e) => settings.setPollInterval(Number(e.target.value))}
            className="w-full rounded-lg border border-gray-600 bg-gray-900 px-3 py-2 text-sm text-gray-200"
          >
            <option value={10_000}>10 seconds</option>
            <option value={30_000}>30 seconds</option>
            <option value={60_000}>1 minute</option>
            <option value={300_000}>5 minutes</option>
          </select>
          <p className="mt-1 text-xs text-gray-500">
            How often to refresh vehicle data from the API
          </p>
        </div>

        {/* Auto-start Docker */}
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-medium text-gray-300">
              Auto-start Docker
            </p>
            <p className="text-xs text-gray-500">
              Automatically launch services when the app opens
            </p>
          </div>
          <button
            onClick={() => settings.setAutoStartDocker(!settings.autoStartDocker)}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
              settings.autoStartDocker ? "bg-brand" : "bg-gray-600"
            }`}
          >
            <span
              className={`inline-block h-4 w-4 rounded-full bg-white transition-transform ${
                settings.autoStartDocker ? "translate-x-6" : "translate-x-1"
              }`}
            />
          </button>
        </div>

        {/* Compose path */}
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-300">
            Compose path
          </label>
          <input
            type="text"
            value={composePath}
            readOnly
            className="w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm text-gray-400"
          />
          <p className="mt-1 text-xs text-gray-500">
            Directory containing docker-compose.yml (auto-detected)
          </p>
        </div>
      </div>
    </div>
  );
}
