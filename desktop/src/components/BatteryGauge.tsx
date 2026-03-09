interface Props {
  level: number | null;
  charging?: boolean | null;
}

export default function BatteryGauge({ level, charging }: Props) {
  if (level == null) {
    return (
      <div className="text-sm text-gray-500">Battery: N/A</div>
    );
  }

  const color =
    level > 50 ? "bg-success" : level > 20 ? "bg-warning" : "bg-danger";

  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-sm">
        <span className="text-gray-400">Battery</span>
        <span className="font-medium">
          {level}%{charging ? " (charging)" : ""}
        </span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-gray-700">
        <div
          className={`h-full rounded-full transition-all duration-500 ${color}`}
          style={{ width: `${Math.min(level, 100)}%` }}
        />
      </div>
    </div>
  );
}
