import { apiFetch } from "./client";

/** Summary returned by GET /vehicles */
export interface VehicleSummary {
  id: string;
  name: string;
  model: string;
  year: string;
  provider: string;
}

/** Full status returned by GET /vehicles/{id}/status */
export interface VehicleStatus {
  battery_percent: number | null;
  is_charging: boolean | null;
  is_plugged_in: number | null;
  charge_remaining_minutes: number | null;
  charge_limits: { ac: number; dc: number } | null;
  ev_range_miles: number | null;
  fuel_range_miles: number | null;
  total_range_miles: number | null;
  doors_locked: boolean | null;
  doors: Record<string, number> | null;
  engine_on: boolean | null;
  climate_on: boolean | null;
  climate_temp: string | null;
  defrost_on: boolean | null;
  location: { lat: number; lon: number } | null;
  odometer: string | null;
  battery_12v_percent: number | null;
  last_synced: string | null;
  power?: {
    home_load_kw: number | null;
    solar_kw: number | null;
    battery_kw: number | null;
    grid_kw: number | null;
    battery_flow: string;
    grid_flow: string;
  } | null;
  impact?: {
    self_powered_percent_estimate: number | null;
    operation_mode: string | null;
    storm_mode_active: boolean;
  } | null;
  energy?: {
    periods: {
      today: {
        generated_kwh: number | null;
        home_used_kwh: number | null;
        battery_charged_kwh: number | null;
        battery_discharged_kwh: number | null;
        grid_imported_kwh: number | null;
        grid_exported_kwh: number | null;
      };
      week: {
        generated_kwh: number | null;
        home_used_kwh: number | null;
        battery_charged_kwh: number | null;
        battery_discharged_kwh: number | null;
        grid_imported_kwh: number | null;
        grid_exported_kwh: number | null;
      };
      month: {
        generated_kwh: number | null;
        home_used_kwh: number | null;
        battery_charged_kwh: number | null;
        battery_discharged_kwh: number | null;
        grid_imported_kwh: number | null;
        grid_exported_kwh: number | null;
      };
    };
  } | null;
  site?: {
    name: string | null;
    backup_reserve_pct: number | null;
    total_capacity_kwh: number | null;
    has_solar: boolean;
    hardware: string[];
    firmware: string[];
    generator_kw: number | null;
  } | null;
}

/** Combined summary + status for UI consumption */
export type Vehicle = VehicleSummary & { status: VehicleStatus | null };

export interface CommandResult {
  status: string;
  message: string;
}

export async function fetchVehicles(token: string): Promise<VehicleSummary[]> {
  const resp = await apiFetch<{ vehicles: VehicleSummary[] }>("/vehicles", { token });
  return resp.vehicles;
}

export function fetchVehicleStatus(
  token: string,
  id: string,
): Promise<VehicleStatus> {
  return apiFetch<VehicleStatus>(
    `/vehicles/${encodeURIComponent(id)}/status`,
    { token },
  );
}

export function sendVehicleCommand(
  token: string,
  id: string,
  command: string,
): Promise<CommandResult> {
  return apiFetch<CommandResult>(
    `/vehicles/${encodeURIComponent(id)}/${command}`,
    { method: "POST", token },
  );
}

export function deleteVehicle(
  token: string,
  id: string,
): Promise<CommandResult> {
  return apiFetch<CommandResult>(
    `/vehicles/${encodeURIComponent(id)}`,
    { method: "DELETE", token },
  );
}
