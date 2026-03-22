import { create } from "zustand";

const VEHICLE_NAME_OVERRIDES_KEY = "vehicle_name_overrides_v1";
const VEHICLE_MODEL_OVERRIDES_KEY = "vehicle_model_overrides_v1";

function readOverrides(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(VEHICLE_NAME_OVERRIDES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    return Object.fromEntries(
      Object.entries(parsed).filter((entry): entry is [string, string] => {
        return typeof entry[0] === "string" && typeof entry[1] === "string";
      }),
    );
  } catch {
    return {};
  }
}

function writeOverrides(overrides: Record<string, string>): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      VEHICLE_NAME_OVERRIDES_KEY,
      JSON.stringify(overrides),
    );
  } catch {
    // Ignore storage errors.
  }
}

function readModelOverrides(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(VEHICLE_MODEL_OVERRIDES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    return Object.fromEntries(
      Object.entries(parsed).filter((entry): entry is [string, string] => {
        return typeof entry[0] === "string" && typeof entry[1] === "string";
      }),
    );
  } catch {
    return {};
  }
}

function writeModelOverrides(overrides: Record<string, string>): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      VEHICLE_MODEL_OVERRIDES_KEY,
      JSON.stringify(overrides),
    );
  } catch {
    // Ignore storage errors.
  }
}

interface VehicleNamesState {
  nameOverrides: Record<string, string>;
  modelOverrides: Record<string, string>;
  setVehicleName: (vehicleId: string, name: string) => void;
  clearVehicleName: (vehicleId: string) => void;
  setVehicleModel: (vehicleId: string, model: string) => void;
  clearVehicleModel: (vehicleId: string) => void;
}

export const useVehicleNamesStore = create<VehicleNamesState>((set, get) => ({
  nameOverrides: readOverrides(),
  modelOverrides: readModelOverrides(),

  setVehicleName: (vehicleId, name) => {
    const id = vehicleId.trim();
    if (!id) return;

    const nextName = name.trim();
    const nextOverrides = { ...get().nameOverrides };

    if (nextName) {
      nextOverrides[id] = nextName;
    } else {
      delete nextOverrides[id];
    }

    writeOverrides(nextOverrides);
    set({ nameOverrides: nextOverrides });
  },

  clearVehicleName: (vehicleId) => {
    const id = vehicleId.trim();
    if (!id) return;

    const nextOverrides = { ...get().nameOverrides };
    delete nextOverrides[id];
    writeOverrides(nextOverrides);
    set({ nameOverrides: nextOverrides });
  },

  setVehicleModel: (vehicleId, model) => {
    const id = vehicleId.trim();
    if (!id) return;

    const nextModel = model.trim();
    const nextOverrides = { ...get().modelOverrides };

    if (nextModel) {
      nextOverrides[id] = nextModel;
    } else {
      delete nextOverrides[id];
    }

    writeModelOverrides(nextOverrides);
    set({ modelOverrides: nextOverrides });
  },

  clearVehicleModel: (vehicleId) => {
    const id = vehicleId.trim();
    if (!id) return;

    const nextOverrides = { ...get().modelOverrides };
    delete nextOverrides[id];
    writeModelOverrides(nextOverrides);
    set({ modelOverrides: nextOverrides });
  },
}));
