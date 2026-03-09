import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { sendVehicleCommand } from "../api/vehicles";
import { useAuthStore } from "../stores/authStore";
import type { LucideIcon } from "lucide-react";

interface Props {
  vehicleId: string;
  command: string;
  label: string;
  icon: LucideIcon;
  variant?: "default" | "danger";
}

export default function CommandButton({
  vehicleId,
  command,
  label,
  icon: Icon,
  variant = "default",
}: Props) {
  const token = useAuthStore((s) => s.getToken)();
  const [feedback, setFeedback] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => sendVehicleCommand(token!, vehicleId, command),
    onSuccess: (data) => {
      setFeedback(data.message);
      setTimeout(() => setFeedback(null), 3000);
    },
    onError: (err) => {
      setFeedback(String(err));
      setTimeout(() => setFeedback(null), 5000);
    },
  });

  const base =
    variant === "danger"
      ? "border-red-700 text-red-400 hover:bg-red-900/30"
      : "border-gray-600 text-gray-300 hover:bg-gray-800";

  return (
    <div className="space-y-1">
      <button
        onClick={() => mutation.mutate()}
        disabled={mutation.isPending || !token}
        className={`inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition-colors disabled:opacity-50 ${base}`}
      >
        <Icon className="h-4 w-4" />
        {mutation.isPending ? "Sending..." : label}
      </button>
      {feedback && (
        <p className="text-xs text-gray-400">{feedback}</p>
      )}
    </div>
  );
}
