import { describe, it, expect } from "vitest";
import { capitalize, formatProviderName, formatSyncTime } from "../format";

describe("capitalize", () => {
  it("capitalizes the first letter", () => {
    expect(capitalize("kia")).toBe("Kia");
  });

  it("returns empty string for empty input", () => {
    expect(capitalize("")).toBe("");
  });

  it("handles single character", () => {
    expect(capitalize("a")).toBe("A");
  });

  it("does not change already capitalized string", () => {
    expect(capitalize("Toyota")).toBe("Toyota");
  });

  it("handles all caps", () => {
    expect(capitalize("BMW")).toBe("BMW");
  });
});

describe("formatSyncTime", () => {
  it("parses a 14-digit timestamp", () => {
    const result = formatSyncTime("20260101120000");
    // Just verify it returns something other than the raw input (time format is locale-dependent)
    expect(result).not.toBe("20260101120000");
  });

  it("returns raw string for non-14-digit input", () => {
    expect(formatSyncTime("short")).toBe("short");
  });

  it("returns raw string for empty input", () => {
    expect(formatSyncTime("")).toBe("");
  });

  it("returns raw string for 13-digit input", () => {
    expect(formatSyncTime("2026010112000")).toBe("2026010112000");
  });

  it("returns raw string for 15-digit input", () => {
    expect(formatSyncTime("202601011200001")).toBe("202601011200001");
  });
});

describe("formatProviderName", () => {
  it("maps tesla_personal to Tesla", () => {
    expect(formatProviderName("tesla_personal")).toBe("Tesla");
  });

  it("formats underscore provider IDs", () => {
    expect(formatProviderName("land_rover")).toBe("Land Rover");
  });

  it("handles empty provider", () => {
    expect(formatProviderName("")).toBe("");
  });
});
