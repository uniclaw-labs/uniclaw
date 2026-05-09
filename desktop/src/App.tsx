import { useEffect, useState } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { load } from "@tauri-apps/plugin-store";
import { invoke } from "@tauri-apps/api/core";
import { useQueryClient } from "@tanstack/react-query";
import Layout from "./components/Layout";
import Dashboard from "./pages/Dashboard";
import VehicleDetail from "./pages/VehicleDetail";
import Services from "./pages/Services";
import Logs from "./pages/Logs";
import Providers from "./pages/Providers";
import Settings from "./pages/Settings";
import SetupWizard from "./pages/SetupWizard";
import { useSetupCheck } from "./hooks/useSetupCheck";
import { useAuthStore } from "./stores/authStore";
import { FolderOpen, Loader2 } from "lucide-react";

// ---------------------------------------------------------------------------
// First-launch: prompt the user to locate their uniclaw git clone so that
// docker compose can find docker-compose.yml.  Shows only once — dismissed
// permanently once set_project_dir succeeds.
// ---------------------------------------------------------------------------
function ProjectDirPrompt({ onConfigured }: { onConfigured: () => void }) {
  const [dirInput, setDirInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    const path = dirInput.trim();
    if (!path) {
      setError("Please enter a directory path.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await invoke("set_project_dir", { path });
      onConfigured();
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-gray-950/90 backdrop-blur-sm">
      <div className="w-full max-w-lg rounded-xl border border-gray-700 bg-gray-900 p-8 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <FolderOpen className="h-6 w-6 text-blue-400" />
          <h2 className="text-lg font-semibold text-white">Locate uniclaw project</h2>
        </div>
        <p className="mb-6 text-sm text-gray-400">
          UniClaw needs to know where you cloned the{" "}
          <span className="font-mono text-gray-300">uniclaw-labs/uniclaw</span> repository. This
          is used to run Docker services with{" "}
          <span className="font-mono text-gray-300">docker compose up</span>.
        </p>
        <p className="mb-2 text-xs font-medium text-gray-400">Project directory</p>
        <input
          type="text"
          value={dirInput}
          onChange={(e) => setDirInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleSave()}
          placeholder="/Users/you/git/uniclaw"
          className="w-full rounded-lg border border-gray-600 bg-gray-800 px-3 py-2 text-sm text-white placeholder-gray-500 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
          autoFocus
        />
        {error && <p className="mt-2 text-xs text-red-400">{error}</p>}
        <button
          onClick={handleSave}
          disabled={saving}
          className="mt-5 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-medium text-white transition hover:bg-blue-500 disabled:opacity-60"
        >
          {saving && <Loader2 className="h-4 w-4 animate-spin" />}
          {saving ? "Saving…" : "Set project directory"}
        </button>
      </div>
    </div>
  );
}

function SetupGuard({ children }: { children: React.ReactNode }) {
  const queryClient = useQueryClient();
  const { data: setupComplete, isLoading } = useSetupCheck();
  const token = useAuthStore((s) => s.getToken)();
  const authLoading = useAuthStore((s) => s.loading);
  const authError = useAuthStore((s) => s.error);

  // Auto-authenticate using stored credentials when setup is done but no token.
  // Only attempt once — don't retry on error (avoids infinite loop when services are down).
  useEffect(() => {
    if (!setupComplete || token || authLoading || authError) return;

    (async () => {
      try {
        const store = await load("app-state.json");
        const deployMode = await store.get<string>("deploy_mode");
        const installDir = await store.get<string>("install_dir");

        if (deployMode === "local" && installDir) {
          const localReady = await invoke<boolean>("local_install_ready", { installDir }).catch(
            () => false,
          );

          if (!localReady) {
            await store.set("setup_complete", false);
            await store.save();
            useAuthStore.getState().clear();
            queryClient.setQueryData(["setup-complete"], false);
            return;
          }

          try {
            await invoke("local_start", { installDir });
            for (let attempt = 0; attempt < 20; attempt++) {
              const ok = await invoke<boolean>("local_health_check").catch(() => false);
              if (ok) break;
              await new Promise((r) => setTimeout(r, 1000));
            }
          } catch {
            // If local start fails, continue to auth attempt so user sees a clear auth error.
          }
        }

        await useAuthStore.getState().refreshFromStoredCredentials();
      } catch {
        // Store not available — user will see auth warning on dashboard
      }
    })();
  }, [setupComplete, token, authLoading, authError, queryClient]);

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-950">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (!setupComplete) {
    return <Navigate to="/setup" replace />;
  }

  // Show spinner while auto-authenticating
  if (!token && authLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-gray-950">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
        <span className="ml-3 text-sm text-gray-400">Authenticating...</span>
      </div>
    );
  }

  return <>{children}</>;
}

export default function App() {
  // Optimistic default: assume configured so the app renders immediately.
  // If is_project_dir_configured returns false the prompt appears on the next
  // tick — avoids a spinner on every launch and keeps tests synchronous.
  const [projectDirConfigured, setProjectDirConfigured] = useState<boolean>(true);

  useEffect(() => {
    invoke<boolean>("is_project_dir_configured")
      .then(setProjectDirConfigured)
      .catch(() => {}); // On error keep assuming configured — don't block
  }, []);

  return (
    <>
      {!projectDirConfigured && (
        <ProjectDirPrompt onConfigured={() => setProjectDirConfigured(true)} />
      )}
      <Routes>
        <Route path="/setup" element={<SetupWizard />} />
        <Route
          element={
            <SetupGuard>
              <Layout />
            </SetupGuard>
          }
        >
          <Route path="/" element={<Dashboard />} />
          <Route path="/vehicles/:id" element={<VehicleDetail />} />
          <Route path="/services" element={<Services />} />
          <Route path="/logs" element={<Logs />} />
          <Route path="/providers" element={<Providers />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}
