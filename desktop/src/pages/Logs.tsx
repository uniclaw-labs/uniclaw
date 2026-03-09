import { useState } from "react";
import { useDockerStatus } from "../hooks/useDocker";
import LogViewer from "../components/LogViewer";

export default function Logs() {
  const { data } = useDockerStatus();
  const services = data?.services ?? [];
  const [selected, setSelected] = useState<string | undefined>(undefined);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Logs</h1>
        <select
          value={selected ?? ""}
          onChange={(e) =>
            setSelected(e.target.value || undefined)
          }
          className="rounded-lg border border-gray-600 bg-gray-900 px-3 py-1.5 text-sm text-gray-300"
        >
          <option value="">All services</option>
          {services.map((s) => (
            <option key={s.name} value={s.name}>
              {s.name}
            </option>
          ))}
        </select>
      </div>

      <LogViewer service={selected} />
    </div>
  );
}
