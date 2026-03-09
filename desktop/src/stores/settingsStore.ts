import { create } from "zustand";

interface SettingsState {
  pollInterval: number;
  autoStartDocker: boolean;
  composePath: string;
  setPollInterval: (ms: number) => void;
  setAutoStartDocker: (v: boolean) => void;
  setComposePath: (p: string) => void;
}

export const useSettingsStore = create<SettingsState>((set) => ({
  pollInterval: 30_000,
  autoStartDocker: false,
  composePath: "",

  setPollInterval: (pollInterval) => set({ pollInterval }),
  setAutoStartDocker: (autoStartDocker) => set({ autoStartDocker }),
  setComposePath: (composePath) => set({ composePath }),
}));
