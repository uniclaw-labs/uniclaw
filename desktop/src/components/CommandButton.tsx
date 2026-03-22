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
  disabled?: boolean;
  onCommandBlocked?: (reason: string) => void;
}

const TESLA_VCP_FALLBACK_MESSAGE =
  "Tesla commands are unavailable for this vehicle. Tesla Vehicle Command Protocol setup is required.";

function parseErrorMessage(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  const jsonStart = raw.indexOf("{");
  const jsonEnd = raw.lastIndexOf("}");

  if (jsonStart >= 0 && jsonEnd > jsonStart) {
    const maybeJson = raw.slice(jsonStart, jsonEnd + 1);
    try {
      const parsed = JSON.parse(maybeJson) as { message?: string };
      if (typeof parsed.message === "string" && parsed.message.trim()) {
        return parsed.message;
      }
    } catch {
      return raw;
    }
  }

  return raw;
}

function isTeslaVcpRequiredError(message: string): boolean {
  const lower = message.toLowerCase();
  return (
    lower.includes("vehicle command protocol required") ||
    lower.includes("endpoint-deprecation-warning")
  );
}

export default function CommandButton({
  vehicleId,
  command,
  label,
  icon: Icon,
  variant = "default",
  disabled = false,
  onCommandBlocked,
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
      const message = parseErrorMessage(err);
      if (isTeslaVcpRequiredError(message)) {
        setFeedback(TESLA_VCP_FALLBACK_MESSAGE);
        onCommandBlocked?.(TESLA_VCP_FALLBACK_MESSAGE);
      } else {
        setFeedback(message);
      }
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
        disabled={mutation.isPending || !token || disabled}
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
