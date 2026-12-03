import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { PiecePanel } from "../src/panels/PiecePanel";

const PIECES = [{ name: "pin" }, { name: "obstacle" }];

function Harness() {
  const [visibility, setVisibility] = useState<Record<string, boolean>>({
    pin: true,
    obstacle: true,
  });
  const [isolated, setIsolated] = useState<string | null>(null);
  return (
    <PiecePanel
      pieces={PIECES}
      visibility={visibility}
      isolated={isolated}
      onVisibilityChange={(name, next) => setVisibility((prev) => ({ ...prev, [name]: next }))}
      onIsolateChange={setIsolated}
    />
  );
}

afterEach(() => cleanup());

describe("PiecePanel", () => {
  it("shows one row per piece with dimensions reading none", () => {
    render(<Harness />);
    expect(screen.getByText("pin")).toBeTruthy();
    expect(screen.getByText("obstacle")).toBeTruthy();
    expect(screen.getAllByText(/Dimensions: none/)).toHaveLength(2);
  });

  it("hides and shows a piece by its row button", () => {
    render(<Harness />);
    const hide = screen.getByRole("button", { name: "Hide pin" });
    fireEvent.click(hide);
    expect(screen.getByRole("button", { name: "Show pin" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show pin" }));
    expect(screen.getByRole("button", { name: "Hide pin" })).toBeTruthy();
  });

  it("isolating one piece is reflected as pressed and dims the others logically", () => {
    render(<Harness />);
    const isolate = screen.getByRole("button", { name: "Isolate pin" });
    fireEvent.click(isolate);
    expect(isolate.getAttribute("aria-pressed")).toBe("true");
    const other = screen.getByRole("button", { name: "Isolate obstacle" });
    expect(other.getAttribute("aria-pressed")).toBe("false");
    fireEvent.click(isolate);
    expect(isolate.getAttribute("aria-pressed")).toBe("false");
  });

  it("every row button is a native tabbable button reachable by keyboard", () => {
    render(<Harness />);
    for (const button of screen.getAllByRole("button")) {
      expect(button.tagName).toBe("BUTTON");
      expect(button.hasAttribute("disabled")).toBe(false);
    }
  });
});
