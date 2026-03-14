import { describe, it, expect, beforeEach } from "vitest";
import { useSettingsStore } from "../settingsStore";

describe("settingsStore", () => {
  beforeEach(() => {
    useSettingsStore.setState({
      pollInterval: 30_000,
      autoStartDocker: false,
      composePath: "",
    });
  });

  it("has correct defaults", () => {
    const state = useSettingsStore.getState();
    expect(state.pollInterval).toBe(30_000);
    expect(state.autoStartDocker).toBe(false);
    expect(state.composePath).toBe("");
  });

  it("setPollInterval updates value", () => {
    useSettingsStore.getState().setPollInterval(60_000);
    expect(useSettingsStore.getState().pollInterval).toBe(60_000);
  });

  it("setAutoStartDocker updates value", () => {
    useSettingsStore.getState().setAutoStartDocker(true);
    expect(useSettingsStore.getState().autoStartDocker).toBe(true);
  });

  it("setComposePath updates value", () => {
    useSettingsStore.getState().setComposePath("/opt/uniclaw");
    expect(useSettingsStore.getState().composePath).toBe("/opt/uniclaw");
  });

  it("multiple updates persist independently", () => {
    useSettingsStore.getState().setPollInterval(10_000);
    useSettingsStore.getState().setAutoStartDocker(true);
    useSettingsStore.getState().setComposePath("/path");
    const state = useSettingsStore.getState();
    expect(state.pollInterval).toBe(10_000);
    expect(state.autoStartDocker).toBe(true);
    expect(state.composePath).toBe("/path");
  });
});
