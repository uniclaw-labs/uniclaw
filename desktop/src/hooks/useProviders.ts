import { useQuery } from "@tanstack/react-query";
import { fetchProviders } from "../api/providers";
import { useAuthStore } from "../stores/authStore";

export function useProviders() {
  const token = useAuthStore((s) => s.getToken)();

  return useQuery({
    queryKey: ["providers"],
    queryFn: () => fetchProviders(token!),
    enabled: !!token,
  });
}
