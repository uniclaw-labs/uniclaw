import { useParams, Link } from "react-router-dom";
import { useEffect, useState } from "react";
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
import { formatProviderName } from "../utils/format";
import { useVehicleNamesStore } from "../stores/vehicleNamesStore";

export default function VehicleDetail() {
  const { id } = useParams<{ id: string }>();
  const { data: v, isLoading, error } = useVehicle(id ?? "");
  const [energyPeriod, setEnergyPeriod] = useState<"today" | "week" | "month">("today");
  const [nameDraft, setNameDraft] = useState("");
  const [modelDraft, setModelDraft] = useState("");
  const [isEditingName, setIsEditingName] = useState(false);
  const [isEditingModel, setIsEditingModel] = useState(false);
  const [commandBlockReason, setCommandBlockReason] = useState<string | null>(null);
  const setVehicleName = useVehicleNamesStore((s) => s.setVehicleName);
  const clearVehicleName = useVehicleNamesStore((s) => s.clearVehicleName);
  const setVehicleModel = useVehicleNamesStore((s) => s.setVehicleModel);
  const clearVehicleModel = useVehicleNamesStore((s) => s.clearVehicleModel);
  const nameOverride = useVehicleNamesStore((s) => (id ? s.nameOverrides[id] ?? "" : ""));
  const modelOverride = useVehicleNamesStore((s) => (id ? s.modelOverrides[id] ?? "" : ""));
  const displayName = (nameOverride || v?.name || "").trim();
  const displayModel = (modelOverride || v?.model || "").trim();

  useEffect(() => {
    setNameDraft(displayName);
  }, [displayName]);

  useEffect(() => {
    setModelDraft(displayModel);
  }, [displayModel]);

  if (isLoading) return <p className="text-gray-400">Loading...</p>;
  if (error) return <p className="text-danger">Error: {String(error)}</p>;
  if (!v) return <p className="text-gray-400">Vehicle not found</p>;

  const s = v.status;
  const isPowerwall = v.id.startsWith("energy_") || v.id.startsWith("tesla_pw_") || v.model.toLowerCase().includes("battery") || v.model.toLowerCase().includes("powerwall");
  const selectedEnergy = s?.energy?.periods?.[energyPeriod] ?? null;

  const energyLabel = energyPeriod === "today" ? "Today" : energyPeriod === "week" ? "This Week" : "This Month";

  const renderKwh = (value: number | null | undefined) => {
    if (value == null) return "n/a";
    return `${value.toFixed(2)} kWh`;
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Link
          to="/"
          className="rounded-lg p-1.5 text-gray-400 transition-colors hover:bg-gray-800 hover:text-gray-200"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            {isEditingModel ? (
              <>
                <input
                  value={modelDraft}
                  onChange={(e) => setModelDraft(e.target.value)}
                  placeholder="Set model label"
                  className="w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-1.5 text-sm text-gray-100 outline-none transition-colors focus:border-brand sm:w-80"
                />
                <button
                  type="button"
                  onClick={() => {
                    setVehicleModel(v.id, modelDraft);
                    setIsEditingModel(false);
                  }}
                  className="rounded-md bg-brand px-2 py-1 text-xs font-medium text-white transition-colors hover:bg-brand-dark"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setModelDraft(displayModel);
                    setIsEditingModel(false);
                  }}
                  className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                >
                  Cancel
                </button>
                {modelOverride && (
                  <button
                    type="button"
                    onClick={() => {
                      clearVehicleModel(v.id);
                      setIsEditingModel(false);
                    }}
                    className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                  >
                    Reset
                  </button>
                )}
              </>
            ) : (
              <>
                <h1 className="text-xl font-semibold">
                  {v.year} {formatProviderName(v.provider)} {displayModel}
                </h1>
                <button
                  type="button"
                  onClick={() => setIsEditingModel(true)}
                  className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                >
                  Edit
                </button>
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {isEditingName ? (
              <>
                <input
                  value={nameDraft}
                  onChange={(e) => setNameDraft(e.target.value)}
                  placeholder="Set display name"
                  className="w-full rounded-lg border border-gray-700 bg-gray-950 px-3 py-1.5 text-sm text-gray-100 outline-none transition-colors focus:border-brand sm:w-80"
                />
                <button
                  type="button"
                  onClick={() => {
                    setVehicleName(v.id, nameDraft);
                    setIsEditingName(false);
                  }}
                  className="rounded-md bg-brand px-2 py-1 text-xs font-medium text-white transition-colors hover:bg-brand-dark"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setNameDraft(displayName);
                    setIsEditingName(false);
                  }}
                  className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                >
                  Cancel
                </button>
                {nameOverride && (
                  <button
                    type="button"
                    onClick={() => {
                      clearVehicleName(v.id);
                      setIsEditingName(false);
                    }}
                    className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                  >
                    Reset
                  </button>
                )}
              </>
            ) : (
              <>
                <p className="text-sm text-gray-500">{displayName || "Unnamed vehicle"}</p>
                <button
                  type="button"
                  onClick={() => setIsEditingName(true)}
                  className="rounded-md border border-gray-700 px-2 py-1 text-xs text-gray-300 transition-colors hover:bg-gray-800"
                >
                  Edit
                </button>
              </>
            )}
          </div>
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

        {s?.location &&
          typeof s.location.lat === "number" &&
          typeof s.location.lon === "number" && (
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

        {s?.power?.home_load_kw != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Home Load</div>
            <p className="mt-1 text-2xl font-semibold">
              {s.power.home_load_kw.toFixed(2)} <span className="text-sm text-gray-400">kW</span>
            </p>
          </div>
        )}

        {s?.power?.solar_kw != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Solar Generation</div>
            <p className="mt-1 text-2xl font-semibold">
              {s.power.solar_kw.toFixed(2)} <span className="text-sm text-gray-400">kW</span>
            </p>
          </div>
        )}

        {s?.power?.battery_kw != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Battery Power</div>
            <p className="mt-1 text-2xl font-semibold">
              {s.power.battery_kw.toFixed(2)} <span className="text-sm text-gray-400">kW</span>
            </p>
            <p className="mt-1 text-xs uppercase tracking-wide text-gray-500">
              {s.power.battery_flow}
            </p>
          </div>
        )}

        {s?.power?.grid_kw != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Grid Power</div>
            <p className="mt-1 text-2xl font-semibold">
              {s.power.grid_kw.toFixed(2)} <span className="text-sm text-gray-400">kW</span>
            </p>
            <p className="mt-1 text-xs uppercase tracking-wide text-gray-500">
              {s.power.grid_flow}
            </p>
          </div>
        )}

        {s?.impact?.self_powered_percent_estimate != null && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Self-Powered (Est.)</div>
            <p className="mt-1 text-2xl font-semibold">
              {s.impact.self_powered_percent_estimate.toFixed(1)}
              <span className="text-sm text-gray-400">%</span>
            </p>
          </div>
        )}

        {(s?.impact?.operation_mode || s?.impact?.storm_mode_active) && (
          <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
            <div className="text-sm text-gray-400">Energy Mode</div>
            <p className="mt-1 text-sm font-medium text-gray-200">
              {s?.impact?.operation_mode || "unknown"}
            </p>
            {s?.impact?.storm_mode_active && (
              <p className="mt-1 text-xs uppercase tracking-wide text-amber-400">Storm Watch Active</p>
            )}
          </div>
        )}
      </div>

      {isPowerwall && s?.site && (
        <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
          <div className="text-sm text-gray-400">Site</div>
          <p className="mt-1 font-medium">{s.site.name || "My Home"}</p>
          <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-gray-400">
            {s.site.total_capacity_kwh != null && (
              <>
                <span>Capacity</span>
                <span className="text-gray-200">{s.site.total_capacity_kwh} kWh</span>
              </>
            )}
            {s.site.backup_reserve_pct != null && (
              <>
                <span>Backup Reserve</span>
                <span className="text-gray-200">{s.site.backup_reserve_pct}%</span>
              </>
            )}
            {s.site.has_solar && (
              <>
                <span>Solar</span>
                <span className="text-gray-200">Connected</span>
              </>
            )}
            {s.site.hardware.length > 0 && (
              <>
                <span>Hardware</span>
                <span className="text-gray-200">{s.site.hardware.join(", ")}</span>
              </>
            )}
            {s.site.firmware.length > 0 && (
              <>
                <span>Firmware</span>
                <span className="text-gray-200">{s.site.firmware[0]}</span>
              </>
            )}
          </div>
        </div>
      )}

      {isPowerwall && (
        <section className="space-y-4">
          <h2 className="text-lg font-semibold">Energy &amp; Impact</h2>
          <div className="flex flex-wrap gap-2">
            {(["today", "week", "month"] as const).map((period) => (
              <button
                key={period}
                type="button"
                onClick={() => setEnergyPeriod(period)}
                className={`rounded-lg border px-3 py-1.5 text-sm transition-colors ${
                  energyPeriod === period
                    ? "border-brand bg-brand/10 text-brand"
                    : "border-gray-700 text-gray-300 hover:border-gray-600 hover:bg-gray-800/50"
                }`}
              >
                {period === "today" ? "Today" : period === "week" ? "Week" : "Month"}
              </button>
            ))}
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Generated ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.generated_kwh)}</p>
            </div>
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Home Used ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.home_used_kwh)}</p>
            </div>
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Grid Import ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.grid_imported_kwh)}</p>
            </div>
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Grid Export ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.grid_exported_kwh)}</p>
            </div>
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Battery Charged ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.battery_charged_kwh)}</p>
            </div>
            <div className="rounded-xl border border-gray-800 bg-gray-900 p-5">
              <div className="text-sm text-gray-400">Battery Discharged ({energyLabel})</div>
              <p className="mt-1 text-xl font-semibold">{renderKwh(selectedEnergy?.battery_discharged_kwh)}</p>
            </div>
          </div>
        </section>
      )}

      {/* Commands */}
      <section>
        <h2 className="mb-3 text-lg font-semibold">Commands</h2>
        {commandBlockReason && (
          <div className="mb-3 rounded-lg border border-amber-700/60 bg-amber-900/20 px-3 py-2 text-sm text-amber-200">
            {commandBlockReason}
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          {isPowerwall ? (
            <>
              <CommandButton vehicleId={v.id} command="refresh" label="Refresh" icon={RefreshCw} />
              <div className="rounded-lg border border-gray-800 bg-gray-900 px-3 py-2 text-sm text-gray-400">
                Telegram: "energy today", "energy week", "energy month", "impact"
              </div>
            </>
          ) : (
            <>
              <CommandButton
                vehicleId={v.id}
                command="lock"
                label="Lock"
                icon={Lock}
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton
                vehicleId={v.id}
                command="unlock"
                label="Unlock"
                icon={Unlock}
                variant="danger"
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton
                vehicleId={v.id}
                command="climate/start"
                label="Climate On"
                icon={Thermometer}
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton
                vehicleId={v.id}
                command="climate/stop"
                label="Climate Off"
                icon={Thermometer}
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton
                vehicleId={v.id}
                command="charge/start"
                label="Start Charge"
                icon={Zap}
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton
                vehicleId={v.id}
                command="charge/stop"
                label="Stop Charge"
                icon={Zap}
                disabled={Boolean(commandBlockReason)}
                onCommandBlocked={setCommandBlockReason}
              />
              <CommandButton vehicleId={v.id} command="refresh" label="Refresh" icon={RefreshCw} />
            </>
          )}
        </div>
      </section>
    </div>
  );
}
