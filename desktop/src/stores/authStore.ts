import { create } from "zustand";
import { invoke } from "@tauri-apps/api/core";
import { load } from "@tauri-apps/plugin-store";

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  scope: string;
}

interface AuthState {
  token: string | null;
  expiresAt: number | null;
  loading: boolean;
  error: string | null;
  authenticate: (clientId: string, clientSecret: string) => Promise<void>;
  refreshFromStoredCredentials: () => Promise<boolean>;
  getToken: () => string | null;
  clear: () => void;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  token: null,
  expiresAt: null,
  loading: false,
  error: null,

  authenticate: async (clientId, clientSecret) => {
    set({ loading: true, error: null });
    try {
      const resp = await invoke<TokenResponse>("acquire_oauth_token", {
        clientId,
        clientSecret,
      });
      set({
        token: resp.access_token,
        expiresAt: Date.now() + resp.expires_in * 1000,
        loading: false,
      });
    } catch (e) {
      set({ error: String(e), loading: false });
    }
  },

  refreshFromStoredCredentials: async () => {
    set({ loading: true, error: null });
    try {
      const store = await load("app-state.json");
      const clientId = await store.get<string>("oauth_client_id");
      const clientSecret = await store.get<string>("oauth_client_secret");
      if (!clientId || !clientSecret) {
        set({ loading: false, error: "Missing OAuth client credentials in app state" });
        return false;
      }

      const decryptedSecret = await invoke<string>("decrypt_store_value", {
        token: clientSecret,
      });
      const resp = await invoke<TokenResponse>("acquire_oauth_token", {
        clientId,
        clientSecret: decryptedSecret,
      });

      set({
        token: resp.access_token,
        expiresAt: Date.now() + resp.expires_in * 1000,
        loading: false,
        error: null,
      });
      return true;
    } catch (e) {
      set({ token: null, expiresAt: null, loading: false, error: String(e) });
      return false;
    }
  },

  getToken: () => {
    const { token, expiresAt } = get();
    if (!token || !expiresAt) return null;
    if (Date.now() >= expiresAt) {
      set({ token: null, expiresAt: null });
      return null;
    }
    return token;
  },

  clear: () => set({ token: null, expiresAt: null, error: null }),
}));
