import { describe, it, expect, vi, beforeEach } from "vitest";
import { fetchVehicles, fetchVehicleStatus, sendVehicleCommand, deleteVehicle } from "../vehicles";
import * as client from "../client";

vi.mock("../client", () => ({
  apiFetch: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

const mockApiFetch = vi.mocked(client.apiFetch);

describe("vehicles API", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
  });

  it("fetchVehicles calls /vehicles with token", async () => {
    mockApiFetch.mockResolvedValue({ vehicles: [{ id: "v1", name: "Car" }] });
    const result = await fetchVehicles("tok");
    expect(mockApiFetch).toHaveBeenCalledWith("/vehicles", { token: "tok" });
    expect(result).toEqual([{ id: "v1", name: "Car" }]);
  });

  it("fetchVehicleStatus URL-encodes the vehicle ID", async () => {
    mockApiFetch.mockResolvedValue({ battery_percent: 80 });
    await fetchVehicleStatus("tok", "id with spaces");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/vehicles/id%20with%20spaces/status",
      { token: "tok" },
    );
  });

  it("sendVehicleCommand sends POST with correct path", async () => {
    mockApiFetch.mockResolvedValue({ status: "ok", message: "Locked" });
    const result = await sendVehicleCommand("tok", "v1", "lock");
    expect(mockApiFetch).toHaveBeenCalledWith("/vehicles/v1/lock", {
      method: "POST",
      token: "tok",
    });
    expect(result.message).toBe("Locked");
  });

  it("sendVehicleCommand URL-encodes vehicle ID", async () => {
    mockApiFetch.mockResolvedValue({ status: "ok", message: "done" });
    await sendVehicleCommand("tok", "a/b", "unlock");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/vehicles/a%2Fb/unlock",
      expect.any(Object),
    );
  });

  it("deleteVehicle sends DELETE with token", async () => {
    mockApiFetch.mockResolvedValue({ status: "ok", message: "Vehicle removed" });
    const result = await deleteVehicle("tok", "v1");
    expect(mockApiFetch).toHaveBeenCalledWith("/vehicles/v1", {
      method: "DELETE",
      token: "tok",
    });
    expect(result.message).toBe("Vehicle removed");
  });

  it("deleteVehicle URL-encodes vehicle ID", async () => {
    mockApiFetch.mockResolvedValue({ status: "ok", message: "Vehicle removed" });
    await deleteVehicle("tok", "a/b");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/vehicles/a%2Fb",
      expect.any(Object),
    );
  });

  it("deleteVehicle propagates API errors", async () => {
    mockApiFetch.mockRejectedValue(new client.ApiError(404, "Vehicle not found"));
    await expect(deleteVehicle("tok", "missing")).rejects.toThrow("Vehicle not found");
  });
});
