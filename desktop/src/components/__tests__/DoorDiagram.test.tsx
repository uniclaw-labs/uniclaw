import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import DoorDiagram from "../DoorDiagram";

describe("DoorDiagram", () => {
  it("shows unknown status when null", () => {
    render(<DoorDiagram isLocked={null} />);
    expect(screen.getByText("Lock status unknown")).toBeInTheDocument();
  });

  it("shows Locked when locked", () => {
    render(<DoorDiagram isLocked={true} />);
    expect(screen.getByText("Locked")).toBeInTheDocument();
  });

  it("shows Unlocked when unlocked", () => {
    render(<DoorDiagram isLocked={false} />);
    expect(screen.getByText("Unlocked")).toBeInTheDocument();
  });

  it("applies success color when locked", () => {
    const { container } = render(<DoorDiagram isLocked={true} />);
    expect(container.firstChild).toHaveClass("text-success");
  });

  it("applies warning color when unlocked", () => {
    const { container } = render(<DoorDiagram isLocked={false} />);
    expect(container.firstChild).toHaveClass("text-warning");
  });
});
