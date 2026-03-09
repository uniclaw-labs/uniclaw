import { useDockerStatus } from "../hooks/useDocker";

export default function StatusBar() {
  const { data, isLoading } = useDockerStatus();

  const running =
    data?.services.filter((s) => s.status === "running").length ?? 0;
  const total = data?.services.length ?? 0;

  let dot = "bg-gray-500";
  if (!isLoading && total > 0) {
    dot = running === total ? "bg-success" : running > 0 ? "bg-warning" : "bg-danger";
  }

  return (
    <div className="flex items-center gap-3 border-t border-gray-800 bg-gray-900 px-4 py-2 text-xs text-gray-400">
      <span className={`inline-block h-2 w-2 rounded-full ${dot}`} />
      {isLoading
        ? "Checking services..."
        : total === 0
          ? "No services detected"
          : `${running}/${total} services running`}
    </div>
  );
}
