import { describe, it, expect } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "../../__tests__/test-utils";
import VehicleCard from "../VehicleCard";
import type { Vehicle } from "../../api/vehicles";

function makeVehicle(overrides?: Partial<Vehicle>): Vehicle {
  return {
    id: "v1",
    name: "Ishan",
    model: "EV9",
    year: "2025",
    provider: "kia",
    status: null,
    ...overrides,
  };
}

describe("VehicleCard", () => {
  it("renders year/provider/model heading", () => {
    renderWithProviders(<VehicleCard vehicle={makeVehicle()} />);
    expect(screen.getByText("2025 Kia EV9")).toBeInTheDocument();
  });

  it("capitalizes provider name", () => {
    renderWithProviders(
      <VehicleCard vehicle={makeVehicle({ provider: "toyota" })} />,
    );
    expect(screen.getByText(/Toyota/)).toBeInTheDocument();
  });

  it("shows nickname as subtitle", () => {
    renderWithProviders(<VehicleCard vehicle={makeVehicle()} />);
    expect(screen.getByText("Ishan")).toBeInTheDocument();
  });

  it("hides nickname when not set", () => {
    renderWithProviders(<VehicleCard vehicle={makeVehicle({ name: "" })} />);
    expect(screen.queryByText("Ishan")).not.toBeInTheDocument();
  });

  it("links to vehicle detail page with URL encoding", () => {
    renderWithProviders(
      <VehicleCard vehicle={makeVehicle({ id: "id with spaces" })} />,
    );
    const link = screen.getByRole("link");
    expect(link.getAttribute("href")).toBe("/vehicles/id%20with%20spaces");
  });

  it("shows range when available", () => {
    renderWithProviders(
      <VehicleCard
        vehicle={makeVehicle({
          status: {
            battery_percent: 80,
            is_charging: false,
            is_plugged_in: null,
            charge_remaining_minutes: null,
            charge_limits: null,
            ev_range_miles: 223.7,
            fuel_range_miles: null,
            total_range_miles: null,
            doors_locked: true,
            doors: null,
            engine_on: false,
            climate_on: false,
            climate_temp: null,
            defrost_on: false,
            location: null,
            odometer: null,
            battery_12v_percent: null,
            last_synced: null,
          },
        })}
      />,
    );
    expect(screen.getByText("224 mi")).toBeInTheDocument();
  });

  it("shows location when available", () => {
    renderWithProviders(
      <VehicleCard
        vehicle={makeVehicle({
          status: {
            battery_percent: null,
            is_charging: null,
            is_plugged_in: null,
            charge_remaining_minutes: null,
            charge_limits: null,
            ev_range_miles: null,
            fuel_range_miles: null,
            total_range_miles: null,
            doors_locked: null,
            doors: null,
            engine_on: null,
            climate_on: null,
            climate_temp: null,
            defrost_on: null,
            location: { lat: 37.7749, lon: -122.4194 },
            odometer: null,
            battery_12v_percent: null,
            last_synced: null,
          },
        })}
      />,
    );
    expect(screen.getByText("37.775, -122.419")).toBeInTheDocument();
  });

  it("renders battery gauge", () => {
    renderWithProviders(
      <VehicleCard
        vehicle={makeVehicle({
          status: {
            battery_percent: 60,
            is_charging: null,
            is_plugged_in: null,
            charge_remaining_minutes: null,
            charge_limits: null,
            ev_range_miles: null,
            fuel_range_miles: null,
            total_range_miles: null,
            doors_locked: null,
            doors: null,
            engine_on: null,
            climate_on: null,
            climate_temp: null,
            defrost_on: null,
            location: null,
            odometer: null,
            battery_12v_percent: null,
            last_synced: null,
          },
        })}
      />,
    );
    expect(screen.getByText("60%")).toBeInTheDocument();
  });

  it("shows last synced time when available", () => {
    renderWithProviders(
      <VehicleCard
        vehicle={makeVehicle({
          status: {
            battery_percent: null,
            is_charging: null,
            is_plugged_in: null,
            charge_remaining_minutes: null,
            charge_limits: null,
            ev_range_miles: null,
            fuel_range_miles: null,
            total_range_miles: null,
            doors_locked: null,
            doors: null,
            engine_on: null,
            climate_on: null,
            climate_temp: null,
            defrost_on: null,
            location: null,
            odometer: null,
            battery_12v_percent: null,
            last_synced: "20250226143000",
          },
        })}
      />,
    );
    expect(screen.getByText(/Synced/)).toBeInTheDocument();
  });
});
