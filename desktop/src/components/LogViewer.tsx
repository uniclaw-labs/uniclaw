import { useState } from "react";
import { useDockerLogs } from "../hooks/useDocker";

interface Props {
  service?: string;
}

export default function LogViewer({ service }: Props) {
  const [lines, setLines] = useState(200);
  const { data, refetch, isFetching } = useDockerLogs(service, lines);

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <button
          onClick={() => refetch()}
          disabled={isFetching}
          className="rounded-lg border border-gray-600 px-3 py-1.5 text-sm font-medium text-gray-300 transition-colors hover:bg-gray-800 disabled:opacity-50"
        >
          {isFetching ? "Loading..." : "Refresh"}
        </button>
        <select
          value={lines}
          onChange={(e) => setLines(Number(e.target.value))}
          className="rounded-lg border border-gray-600 bg-gray-900 px-3 py-1.5 text-sm text-gray-300"
        >
          <option value={50}>50 lines</option>
          <option value={200}>200 lines</option>
          <option value={500}>500 lines</option>
          <option value={1000}>1000 lines</option>
        </select>
      </div>

      <pre className="max-h-[600px] overflow-auto rounded-lg bg-gray-900 p-4 font-mono text-xs leading-relaxed text-gray-300">
        {data || "Click Refresh to load logs."}
      </pre>
    </div>
  );
}
