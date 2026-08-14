import { apiFetch } from "./client";
import { invoke } from "@tauri-apps/api/core";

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

interface VehicleIntentResponse {
  intent_id: string;
  policy: string;
  expires_in: number;
  status: "pending";
}

interface VehicleIntentApprovalResponse {
  confirm_token: string;
  expires_in: number;
  policy: string;
  status: "approved";
}

export async function fetchVehicles(token: string): Promise<VehicleSummary[]> {
  const resp = await apiFetch<{ vehicles: VehicleSummary[] }>("/vehicles", {
    token,
  });
  return resp.vehicles;
}

async function getConfirmToken(
  token: string,
  id: string,
  command: string,
): Promise<string> {
  const vehicleId = encodeURIComponent(id);
  const action = command.replaceAll("/", "_");
  const intent = await apiFetch<VehicleIntentResponse>(
    `/vehicles/${vehicleId}/intent`,
    {
      method: "POST",
      token,
      body: { action, params: {} },
    },
  );
  const approveBody: { approval_method: string; step_up_proof?: string } = {
    approval_method: intent.policy,
  };
  if (intent.policy === "step_up") {
    approveBody.step_up_proof = await invoke<string>("touch_id_authenticate", {
      intentId: intent.intent_id,
      reason: `Authenticate to confirm: ${action.replaceAll("_", " ")}`,
    });
  }
  const approved = await apiFetch<VehicleIntentApprovalResponse>(
    `/vehicles/${vehicleId}/intent/${encodeURIComponent(intent.intent_id)}/approve`,
    {
      method: "POST",
      token,
      body: approveBody,
    },
  );
  return approved.confirm_token;
}

export function fetchVehicleStatus(
  token: string,
  id: string,
): Promise<VehicleStatus> {
  return apiFetch<VehicleStatus>(`/vehicles/${encodeURIComponent(id)}/status`, {
    token,
  });
}

export async function sendVehicleCommand(
  token: string,
  id: string,
  command: string,
): Promise<CommandResult> {
  const confirmToken = await getConfirmToken(token, id, command);
  return apiFetch<CommandResult>(
    `/vehicles/${encodeURIComponent(id)}/${command}`,
    { method: "POST", token, headers: { "X-Confirm-Token": confirmToken } },
  );
}

export function deleteVehicle(
  token: string,
  id: string,
): Promise<CommandResult> {
  return apiFetch<CommandResult>(`/vehicles/${encodeURIComponent(id)}`, {
    method: "DELETE",
    token,
  });
}
