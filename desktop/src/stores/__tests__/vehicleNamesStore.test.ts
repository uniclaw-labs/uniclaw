import { beforeEach, describe, expect, it } from "vitest";
import { useVehicleNamesStore } from "../vehicleNamesStore";

describe("vehicleNamesStore", () => {
  beforeEach(() => {
    window.localStorage.removeItem("vehicle_name_overrides_v1");
    window.localStorage.removeItem("vehicle_model_overrides_v1");
    useVehicleNamesStore.setState({ nameOverrides: {}, modelOverrides: {} });
  });

  it("stores a renamed vehicle", () => {
    useVehicleNamesStore.getState().setVehicleName("v1", "My Daily Driver");

    const state = useVehicleNamesStore.getState();
    expect(state.nameOverrides.v1).toBe("My Daily Driver");
    expect(window.localStorage.getItem("vehicle_name_overrides_v1")).toContain("My Daily Driver");
  });

  it("removes override when blank name is set", () => {
    useVehicleNamesStore.getState().setVehicleName("v1", "Alias");
    useVehicleNamesStore.getState().setVehicleName("v1", "   ");

    const state = useVehicleNamesStore.getState();
    expect(state.nameOverrides.v1).toBeUndefined();
  });

  it("clearVehicleName removes existing override", () => {
    useVehicleNamesStore.getState().setVehicleName("v1", "Alias");
    useVehicleNamesStore.getState().clearVehicleName("v1");

    const state = useVehicleNamesStore.getState();
    expect(state.nameOverrides.v1).toBeUndefined();
  });

  it("stores a custom model label", () => {
    useVehicleNamesStore.getState().setVehicleModel("v1", "Home Battery");

    const state = useVehicleNamesStore.getState();
    expect(state.modelOverrides.v1).toBe("Home Battery");
    expect(window.localStorage.getItem("vehicle_model_overrides_v1")).toContain("Home Battery");
  });

  it("clearVehicleModel removes existing model override", () => {
    useVehicleNamesStore.getState().setVehicleModel("v1", "Home Battery");
    useVehicleNamesStore.getState().clearVehicleModel("v1");

    const state = useVehicleNamesStore.getState();
    expect(state.modelOverrides.v1).toBeUndefined();
  });
});
