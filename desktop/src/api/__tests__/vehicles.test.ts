import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  fetchVehicles,
  fetchVehicleStatus,
  sendVehicleCommand,
  deleteVehicle,
} from "../vehicles";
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

vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(),
}));

import { invoke } from "@tauri-apps/api/core";

const mockApiFetch = vi.mocked(client.apiFetch);
const mockInvoke = vi.mocked(invoke);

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
    mockApiFetch
      .mockResolvedValueOnce({ intent_id: "intent-1", policy: "owner_confirm" })
      .mockResolvedValueOnce({ confirm_token: "ct-1" })
      .mockResolvedValueOnce({ status: "ok", message: "Locked" });
    const result = await sendVehicleCommand("tok", "v1", "lock");
    expect(mockApiFetch).toHaveBeenNthCalledWith(1, "/vehicles/v1/intent", {
      method: "POST",
      token: "tok",
      body: { action: "lock", params: {} },
    });
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      2,
      "/vehicles/v1/intent/intent-1/approve",
      {
        method: "POST",
        token: "tok",
        body: { approval_method: "owner_confirm" },
      },
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(3, "/vehicles/v1/lock", {
      method: "POST",
      token: "tok",
      headers: { "X-Confirm-Token": "ct-1" },
    });
    expect(result.message).toBe("Locked");
  });

  it("sendVehicleCommand URL-encodes vehicle ID", async () => {
    mockApiFetch
      .mockResolvedValueOnce({ intent_id: "intent/1", policy: "owner_confirm" })
      .mockResolvedValueOnce({ confirm_token: "ct-1" })
      .mockResolvedValueOnce({ status: "ok", message: "done" });
    await sendVehicleCommand("tok", "a/b", "unlock");
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      1,
      "/vehicles/a%2Fb/intent",
      expect.any(Object),
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      2,
      "/vehicles/a%2Fb/intent/intent%2F1/approve",
      expect.any(Object),
    );
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      3,
      "/vehicles/a%2Fb/unlock",
      expect.any(Object),
    );
  });

  it("deleteVehicle sends DELETE with token", async () => {
    mockApiFetch.mockResolvedValue({
      status: "ok",
      message: "Vehicle removed",
    });
    const result = await deleteVehicle("tok", "v1");
    expect(mockApiFetch).toHaveBeenCalledWith("/vehicles/v1", {
      method: "DELETE",
      token: "tok",
    });
    expect(result.message).toBe("Vehicle removed");
  });

  it("deleteVehicle URL-encodes vehicle ID", async () => {
    mockApiFetch.mockResolvedValue({
      status: "ok",
      message: "Vehicle removed",
    });
    await deleteVehicle("tok", "a/b");
    expect(mockApiFetch).toHaveBeenCalledWith(
      "/vehicles/a%2Fb",
      expect.any(Object),
    );
  });

  it("deleteVehicle propagates API errors", async () => {
    mockApiFetch.mockRejectedValue(
      new client.ApiError(404, "Vehicle not found"),
    );
    await expect(deleteVehicle("tok", "missing")).rejects.toThrow(
      "Vehicle not found",
    );
  });
});

describe("vehicles API step-up", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockInvoke.mockReset();
  });

  it("invokes touch_id_authenticate when policy is step_up", async () => {
    mockInvoke.mockResolvedValue("touch_id:12345:abcdef");
    mockApiFetch
      .mockResolvedValueOnce({ intent_id: "intent-9", policy: "step_up" })
      .mockResolvedValueOnce({ confirm_token: "ct-9" })
      .mockResolvedValueOnce({ status: "ok", message: "Unlocked" });

    await sendVehicleCommand("tok", "v1", "unlock");

    expect(mockInvoke).toHaveBeenCalledWith("touch_id_authenticate", {
      intentId: "intent-9",
      reason: "Authenticate to confirm: unlock",
    });
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      2,
      "/vehicles/v1/intent/intent-9/approve",
      {
        method: "POST",
        token: "tok",
        body: { approval_method: "step_up", step_up_proof: "touch_id:12345:abcdef" },
      },
    );
  });

  it("does not invoke touch_id_authenticate for owner_confirm policy", async () => {
    mockApiFetch
      .mockResolvedValueOnce({ intent_id: "intent-1", policy: "owner_confirm" })
      .mockResolvedValueOnce({ confirm_token: "ct-1" })
      .mockResolvedValueOnce({ status: "ok", message: "Locked" });

    await sendVehicleCommand("tok", "v1", "lock");

    expect(mockInvoke).not.toHaveBeenCalled();
    expect(mockApiFetch).toHaveBeenNthCalledWith(
      2,
      "/vehicles/v1/intent/intent-1/approve",
      {
        method: "POST",
        token: "tok",
        body: { approval_method: "owner_confirm" },
      },
    );
  });

  it("propagates a cancelled Touch ID prompt", async () => {
    mockInvoke.mockRejectedValue(new Error("Touch ID was cancelled or is unavailable"));
    mockApiFetch.mockResolvedValueOnce({ intent_id: "intent-9", policy: "step_up" });

    await expect(sendVehicleCommand("tok", "v1", "unlock")).rejects.toThrow(
      "Touch ID was cancelled or is unavailable",
    );
  });
});
