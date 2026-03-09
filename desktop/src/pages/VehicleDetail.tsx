import { useParams, Link } from "react-router-dom";
import {
  ArrowLeft,
  Lock,
  Unlock,
  Thermometer,
  Zap,
  MapPin,
  Gauge,
  RefreshCw,
} from "lucide-react";
import { useVehicle } from "../hooks/useVehicles";
import BatteryGauge from "../components/BatteryGauge";
import DoorDiagram from "../components/DoorDiagram";
import CommandButton from "../components/CommandButton";

export default function VehicleDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: v, isLoading, error } = useVehicle(id ?? "");

  if (isLoading) return <p className="text-gray-400">Loading...</p>;
  if (error) return <p className="text-danger">Error: {String(error)}</p>;
  if (!v) return <p className="text-gray-400">Vehicle not found</p>;

  const s = v.status;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Link
          to="/"
          className="rounded-lg p-1.5 text-gray-400 transition-colors hover:bg-gray-800 hover:text-gray-200"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div>
          <h1 className="text-xl font-semibold">
            {v.year} {v.provider.charAt(0).toUpperCase() + v.provider.slice(1)} {v.model}
          </h1>
          {v.name && (
            <p className="text-sm text-gray-500">{v.name}</p>
          )}
        </div>
      </div>

      {/* Status grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
          <BatteryGauge level={s?.battery_percent ?? null} charging={s?.is_charging ?? null} />
        </div>

        <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
          <DoorDiagram isLocked={s?.doors_locked ?? null} />
        </div>

        {s?.ev_range_miles != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="flex items-center gap-2 text-sm text-gray-400">
              <Gauge className="h-4 w-4" />
              Range
            </div>
            <p className="mt-1 text-2xl font-semibold">
              {Math.round(s.ev_range_miles)}{" "}
              <span className="text-sm text-gray-400">mi</span>
            </p>
          </div>
        )}

        {s?.odometer != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Odometer</div>
            <p className="mt-1 text-2xl font-semibold">
              {Number(s.odometer).toLocaleString()}{" "}
              <span className="text-sm text-gray-400">mi</span>
            </p>
          </div>
        )}

        {s?.location && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="flex items-center gap-2 text-sm text-gray-400">
              <MapPin className="h-4 w-4" />
              Location
            </div>
            <p className="mt-1 text-sm font-medium">
              {s.location.lat.toFixed(5)},{" "}
              {s.location.lon.toFixed(5)}
            </p>
          </div>
        )}

        {s?.charge_limits && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="flex items-center gap-2 text-sm text-gray-400">
              <Zap className="h-4 w-4" />
              Charge Limits
            </div>
            <p className="mt-1 text-sm font-medium">
              AC: {s.charge_limits.ac}% &middot; DC: {s.charge_limits.dc}%
            </p>
          </div>
        )}
      </div>

      {/* Commands */}
      <section>
        <h2 className="mb-3 text-lg font-semibold">Commands</h2>
        <div className="flex flex-wrap gap-3">
          <CommandButton vehicleId={v.id} command="lock" label="Lock" icon={Lock} />
          <CommandButton vehicleId={v.id} command="unlock" label="Unlock" icon={Unlock} variant="danger" />
          <CommandButton vehicleId={v.id} command="climate/start" label="Climate On" icon={Thermometer} />
          <CommandButton vehicleId={v.id} command="climate/stop" label="Climate Off" icon={Thermometer} />
          <CommandButton vehicleId={v.id} command="charge/start" label="Start Charge" icon={Zap} />
          <CommandButton vehicleId={v.id} command="charge/stop" label="Stop Charge" icon={Zap} />
          <CommandButton vehicleId={v.id} command="refresh" label="Refresh" icon={RefreshCw} />
        </div>
      </section>
    </div>
  );
}
