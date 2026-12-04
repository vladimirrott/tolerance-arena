import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunStatus } from "../src/api/client";

vi.mock("../src/scene/createScene", () => ({ createScene: vi.fn() }));

import { Results } from "../src/analyze/Results";
import { RunAnnouncer } from "../src/analyze/RunAnnouncer";
import { GuideProvider } from "../src/guide/GuideProvider";

function status(overrides: Partial<RunStatus> = {}): RunStatus {
  return {
    run_id: "run-one",
    kind: "verify",
    mechanism: "rotating-pin",
    analysis: "verify",
    status: "completed",
    verdict: "violated",
    result_id: "result-1",
    conclusion: "failure_found",
    scope: "Checked the pair pin/obstacle at this one pose only.",
    search_status: null,
    artifacts: [],
    fixture: null,
    progress: null,
    summary: null,
    request: {},
    created_at: null,
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

function results(run: RunStatus) {
  return (
    <GuideProvider>
      <Results
        status={run}
        findings={null}
        replay={null}
        scene={null}
        theme="dark"
        mechanism={undefined}
        storedLattice={null}
        onReplay={() => {}}
        onSceneError={() => {}}
      />
    </GuideProvider>
  );
}

function reducedMotion(reduce: boolean) {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: reduce && query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
    onchange: null,
  }));
}

describe("a finished run takes the reader to its verdict", () => {
  let scrollIntoView: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    reducedMotion(false);
    window.localStorage.clear();
    scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView as unknown as typeof Element.prototype.scrollIntoView;
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
  });

  it("scrolls the verdict to the top and moves focus to its heading", () => {
    render(results(status()));
    const heading = screen.getByRole("heading", { level: 2, name: /violation found/i });
    expect(heading.id).toBe("verdict-title");
    expect(heading.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(heading);
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
    const scrolled = scrollIntoView.mock.contexts[0] as HTMLElement;
    expect(scrolled.getAttribute("data-section")).toBe("verdict");
  });

  it("scrolls without animation when the reader asks for reduced motion", () => {
    reducedMotion(true);
    render(results(status()));
    expect(scrollIntoView).toHaveBeenCalledWith({ block: "start", behavior: "auto" });
  });

  it("does not scroll again while the same run loads its findings or replay", () => {
    const view = render(results(status()));
    view.rerender(results(status({ artifacts: ["run.json"] })));
    view.rerender(results(status({ mesh_error: "none" })));
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
  });

  it("scrolls again for another run", () => {
    const view = render(results(status()));
    view.rerender(results(status({ run_id: "run-two" })));
    expect(scrollIntoView).toHaveBeenCalledTimes(2);
  });

  it("still focuses the heading where the browser has no scrollIntoView", () => {
    delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    render(results(status()));
    expect(document.activeElement?.id).toBe("verdict-title");
  });
});

describe("the run announcer", () => {
  afterEach(cleanup);

  it("is a polite live region that exists before the run ends, and says nothing while it runs", () => {
    const view = render(<RunAnnouncer status={status({ status: "running", conclusion: null })} />);
    const region = screen.getByRole("status");
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.textContent).toBe("");
    view.rerender(<RunAnnouncer status={status()} />);
    expect(screen.getByRole("status")).toBe(region);
    expect(region.textContent).toBe("Run finished. Violation found.");
  });

  it("announces a run that ended without a verdict in the words of the outcome", () => {
    render(<RunAnnouncer status={status({ status: "cancelled", conclusion: null, analysis: "search" })} />);
    expect(screen.getByRole("status").textContent).toBe(
      "Run finished. Run cancelled: no verdict. 0 poses measured before the stop.",
    );
  });

  it("says nothing before any run", () => {
    render(<RunAnnouncer status={null} />);
    expect(screen.getByRole("status").textContent).toBe("");
  });
});
