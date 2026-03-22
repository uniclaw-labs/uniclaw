import { useEffect } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { load } from "@tauri-apps/plugin-store";
import { invoke } from "@tauri-apps/api/core";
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
import { Loader2 } from "lucide-react";

function SetupGuard({ children }: { children: React.ReactNode }) {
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
        const clientId = await store.get<string>("oauth_client_id");
        const clientSecret = await store.get<string>("oauth_client_secret");
        if (clientId && clientSecret) {
          const decryptedSecret = await invoke<string>("decrypt_store_value", { token: clientSecret });
          useAuthStore.getState().authenticate(clientId, decryptedSecret);
        }
      } catch {
        // Store not available — user will see auth warning on dashboard
      }
    })();
  }, [setupComplete, token, authLoading, authError]);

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
  return (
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
  );
}
