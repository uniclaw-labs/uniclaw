import { Link } from "react-router-dom";
import { Car, MapPin, Gauge } from "lucide-react";
import BatteryGauge from "./BatteryGauge";
import DoorDiagram from "./DoorDiagram";
import type { Vehicle } from "../api/vehicles";
import { capitalize, formatSyncTime } from "../utils/format";

interface Props {
  vehicle: Vehicle;
}

export default function VehicleCard({ vehicle: v }: Props) {
  const s = v.status;

  return (
    <Link
      to={`/vehicles/${encodeURIComponent(v.id)}`}
      className="block rounded-xl border border-gray-800 bg-gray-900 p-5 transition-colors hover:border-gray-700"
    >
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand/10">
            <Car className="h-5 w-5 text-brand" />
          </div>
          <div>
            <h3 className="font-semibold">
              {v.year} {capitalize(v.provider)} {v.model}
            </h3>
            {v.name && (
              <p className="text-xs text-gray-500">{v.name}</p>
            )}
          </div>
        </div>
        <DoorDiagram isLocked={s?.doors_locked ?? null} />
      </div>

      <BatteryGauge level={s?.battery_percent ?? null} charging={s?.is_charging ?? null} />

      <div className="mt-4 flex items-center gap-4 text-xs text-gray-400">
        {s?.ev_range_miles != null && (
          <span className="flex items-center gap-1">
            <Gauge className="h-3 w-3" />
            {Math.round(s.ev_range_miles)} mi
          </span>
        )}
        {s?.location && (
          <span className="flex items-center gap-1">
            <MapPin className="h-3 w-3" />
            {s.location.lat.toFixed(3)}, {s.location.lon.toFixed(3)}
          </span>
        )}
      </div>

      {s?.last_synced && (
        <p className="mt-3 text-xs text-gray-600">
          Synced {formatSyncTime(s.last_synced)}
        </p>
      )}
    </Link>
  );
}

