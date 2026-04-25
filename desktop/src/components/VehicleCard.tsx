import { Link } from "react-router-dom";
import { Car, MapPin, Gauge, Trash2 } from "lucide-react";
import BatteryGauge from "./BatteryGauge";
import DoorDiagram from "./DoorDiagram";
import type { Vehicle } from "../api/vehicles";
import { formatProviderName, formatSyncTime } from "../utils/format";

interface Props {
  vehicle: Vehicle;
  onDelete?: (id: string) => void;
}

export default function VehicleCard({ vehicle: v, onDelete }: Props) {
  const s = v.status;
  // Energy sites (Powerwalls, Solar) auto-register from the provider — deleting
  // them from the registry is confusing because they reappear on restart.
  const isEnergySite = v.id.startsWith("energy_");

  return (
    <div className="relative rounded-xl border border-gray-800 bg-gray-900 transition-colors hover:border-gray-700">
      {onDelete && !isEnergySite && (
        <button
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onDelete(v.id);
          }}
          className="absolute right-3 top-3 rounded-md p-1.5 text-gray-500 transition-colors hover:bg-red-950 hover:text-red-400"
          aria-label={`Delete ${v.name || v.model}`}
        >
          <Trash2 className="h-4 w-4" />
        </button>
      )}

      <Link
        to={`/vehicles/${encodeURIComponent(v.id)}`}
        className="block p-5"
      >
        <div className="mb-4 flex items-center justify-between pr-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand/10">
              <Car className="h-5 w-5 text-brand" />
            </div>
            <div>
              <h3 className="font-semibold">
                {v.year} {formatProviderName(v.provider)} {v.model}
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
          {s?.location &&
            typeof s.location.lat === "number" &&
            typeof s.location.lon === "number" && (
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
    </div>
  );
}
