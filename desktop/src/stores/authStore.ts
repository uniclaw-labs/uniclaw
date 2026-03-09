import { create } from "zustand";
import { invoke } from "@tauri-apps/api/core";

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
