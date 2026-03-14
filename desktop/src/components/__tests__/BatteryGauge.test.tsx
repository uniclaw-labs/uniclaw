import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import BatteryGauge from "../BatteryGauge";

describe("BatteryGauge", () => {
  it("shows N/A when level is null", () => {
    render(<BatteryGauge level={null} />);
    expect(screen.getByText("Battery: N/A")).toBeInTheDocument();
  });

  it("shows percentage when level is provided", () => {
    render(<BatteryGauge level={75} />);
    expect(screen.getByText("75%")).toBeInTheDocument();
  });

  it("shows charging text when charging", () => {
    render(<BatteryGauge level={50} charging={true} />);
    expect(screen.getByText("50% (charging)")).toBeInTheDocument();
  });

  it("uses green color when level > 50", () => {
    const { container } = render(<BatteryGauge level={75} />);
    const bar = container.querySelector(".bg-success");
    expect(bar).toBeInTheDocument();
  });

  it("uses yellow color when level > 20 and <= 50", () => {
    const { container } = render(<BatteryGauge level={35} />);
    const bar = container.querySelector(".bg-warning");
    expect(bar).toBeInTheDocument();
  });

  it("uses red color when level <= 20", () => {
    const { container } = render(<BatteryGauge level={15} />);
    const bar = container.querySelector(".bg-danger");
    expect(bar).toBeInTheDocument();
  });

  it("clamps bar width at 100%", () => {
    const { container } = render(<BatteryGauge level={150} />);
    const bar = container.querySelector("[style]");
    expect(bar?.getAttribute("style")).toContain("width: 100%");
  });

  it("does not show charging when charging is null", () => {
    render(<BatteryGauge level={50} charging={null} />);
    expect(screen.getByText("50%")).toBeInTheDocument();
    expect(screen.queryByText(/charging/)).not.toBeInTheDocument();
  });
});
