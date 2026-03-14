import { describe, it, expect, vi, beforeEach } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import {
  dockerCheck,
  dockerStatus,
  dockerStart,
  dockerStop,
  dockerRestart,
  dockerLogs,
} from "../docker";

const mockInvoke = vi.mocked(invoke);

describe("docker API", () => {
  beforeEach(() => {
    mockInvoke.mockReset();
  });

  it("dockerCheck invokes docker_check", async () => {
    const info = { docker_running: true, compose_available: true, compose_version: "2.24" };
    mockInvoke.mockResolvedValue(info);
    const result = await dockerCheck();
    expect(mockInvoke).toHaveBeenCalledWith("docker_check");
    expect(result).toEqual(info);
  });

  it("dockerStatus invokes docker_status", async () => {
    const status = { services: [], compose_available: true };
    mockInvoke.mockResolvedValue(status);
    const result = await dockerStatus();
    expect(mockInvoke).toHaveBeenCalledWith("docker_status");
    expect(result).toEqual(status);
  });

  it("dockerStart invokes docker_start with args", async () => {
    mockInvoke.mockResolvedValue(undefined);
    await dockerStart(["vehicle-service"], true);
    expect(mockInvoke).toHaveBeenCalledWith("docker_start", {
      services: ["vehicle-service"],
      build: true,
    });
  });

  it("dockerStart invokes docker_start without args", async () => {
    mockInvoke.mockResolvedValue(undefined);
    await dockerStart();
    expect(mockInvoke).toHaveBeenCalledWith("docker_start", {
      services: undefined,
      build: undefined,
    });
  });

  it("dockerStop invokes docker_stop", async () => {
    mockInvoke.mockResolvedValue(undefined);
    await dockerStop();
    expect(mockInvoke).toHaveBeenCalledWith("docker_stop");
  });

  it("dockerRestart invokes docker_restart with service", async () => {
    mockInvoke.mockResolvedValue(undefined);
    await dockerRestart("zeroclaw");
    expect(mockInvoke).toHaveBeenCalledWith("docker_restart", {
      service: "zeroclaw",
    });
  });

  it("dockerLogs invokes docker_logs with args", async () => {
    mockInvoke.mockResolvedValue("log output");
    const result = await dockerLogs("vehicle-api", 100);
    expect(mockInvoke).toHaveBeenCalledWith("docker_logs", {
      service: "vehicle-api",
      lines: 100,
    });
    expect(result).toBe("log output");
  });

  it("dockerLogs invokes docker_logs without args", async () => {
    mockInvoke.mockResolvedValue("");
    await dockerLogs();
    expect(mockInvoke).toHaveBeenCalledWith("docker_logs", {
      service: undefined,
      lines: undefined,
    });
  });
});
