import { useQuery } from "@tanstack/react-query";
import { load } from "@tauri-apps/plugin-store";

export function useSetupCheck() {
  return useQuery({
    queryKey: ["setup-complete"],
    queryFn: async () => {
      const store = await load("app-state.json");
      const complete = await store.get<boolean>("setup_complete");
      return complete === true;
    },
    staleTime: Infinity,
  });
}
