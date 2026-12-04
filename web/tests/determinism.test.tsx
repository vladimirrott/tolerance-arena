import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BADGE_LABELS } from "../src/guide/copy";
import { DeterminismBadge } from "../src/guide/DeterminismBadge";
import { DeterminismPanel } from "../src/guide/DeterminismPanel";
import { DeterminismProvider } from "../src/guide/DeterminismProvider";
import { GuideProvider } from "../src/guide/GuideProvider";

const STATEMENTS = [
  {
    id: "verdict",
    subject: "The verdict",
    class: "deterministic",
    reason: "Code classifies the measured gap against the requirement.",
    sources: [{ file: "src/tolerance_arena/verify.py", snippet: "def classify_clearance" }],
  },
  {
    id: "analyst-proposals",
    subject: "The analyst's choice of poses",
    class: "depends_on_model",
    reason: "A hosted language model proposes the poses.",
    sources: [{ file: "src/tolerance_arena/agents/gateway.py", snippet: "temperature" }],
  },
  {
    id: "timing",
    subject: "Wall-clock timing",
    class: "depends_on_environment",
    reason: "Timing depends on the machine and its load.",
    sources: [{ file: "src/tolerance_arena/worker.py", snippet: "deadline" }],
  },
];

function stub(body: unknown, ok = true) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok, status: ok ? 200 : 500, json: async () => body })),
  );
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("determinism badges", () => {
  it("names the class and states the reason from the API statement", async () => {
    stub({ statements: STATEMENTS });
    render(
      <DeterminismProvider>
        <DeterminismBadge id="verdict" />
        <DeterminismBadge id="analyst-proposals" />
        <DeterminismBadge id="timing" />
      </DeterminismProvider>,
    );
    expect(await screen.findByText(BADGE_LABELS.deterministic)).toBeTruthy();
    expect(screen.getByText(BADGE_LABELS.depends_on_model)).toBeTruthy();
    expect(screen.getByText(BADGE_LABELS.depends_on_environment)).toBeTruthy();
    expect(screen.getByText(STATEMENTS[0].reason)).toBeTruthy();
    expect(screen.getByText(STATEMENTS[1].reason)).toBeTruthy();
  });

  it("marks each badge with its class for styling and tests", async () => {
    stub({ statements: STATEMENTS });
    const { container } = render(
      <DeterminismProvider>
        <DeterminismBadge id="verdict" />
      </DeterminismProvider>,
    );
    await screen.findByText(BADGE_LABELS.deterministic);
    expect(container.querySelector('[data-determinism="deterministic"]')).toBeTruthy();
  });

  it("renders nothing for an id the API does not state, and nothing when the API fails", async () => {
    stub({ statements: STATEMENTS });
    const missing = render(
      <DeterminismProvider>
        <DeterminismBadge id="not-a-statement" />
      </DeterminismProvider>,
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(missing.container.querySelector("[data-determinism]")).toBeNull();
    missing.unmount();
    stub({ error: { code: "x", message: "y" } }, false);
    const failed = render(
      <DeterminismProvider>
        <DeterminismBadge id="verdict" />
      </DeterminismProvider>,
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(failed.container.querySelector("[data-determinism]")).toBeNull();
  });
});

describe("the what-is-deterministic panel", () => {
  it("lists every statement with its sources while the guide is on", async () => {
    stub({ statements: STATEMENTS });
    render(
      <GuideProvider>
        <DeterminismProvider>
          <DeterminismPanel />
        </DeterminismProvider>
      </GuideProvider>,
    );
    expect(await screen.findByText(STATEMENTS[0].subject)).toBeTruthy();
    expect(screen.getByText(STATEMENTS[1].subject)).toBeTruthy();
    expect(screen.getByText(/verify\.py/)).toBeTruthy();
  });

  it("is absent while the guide is off", async () => {
    window.history.replaceState(null, "", "/?guide=off");
    stub({ statements: STATEMENTS });
    const { container } = render(
      <GuideProvider>
        <DeterminismProvider>
          <DeterminismPanel />
        </DeterminismProvider>
      </GuideProvider>,
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(container.querySelector("[data-determinism-panel]")).toBeNull();
  });
});

describe("a determinism list that cannot be loaded", () => {
  const panel = () => (
    <GuideProvider>
      <DeterminismProvider>
        <DeterminismPanel />
      </DeterminismProvider>
    </GuideProvider>
  );

  it("is reported, so a reader knows the labels are missing and not absent by design", async () => {
    stub({ error: { code: "determinism_unreadable", message: "a source file is missing" } }, false);
    render(panel());
    const note = await screen.findByText(/determinism labels are not available/i);
    expect(note.textContent).toContain("determinism_unreadable");
    expect(note.getAttribute("role")).toBe("status");
  });

  it("is reported for a body that holds no list of statements, and for an empty list", async () => {
    stub({ statements: 5 });
    const garbled = render(panel());
    expect(await garbled.findByText(/determinism labels are not available/i)).toBeTruthy();
    garbled.unmount();
    stub({ statements: [] });
    const empty = render(panel());
    expect(await empty.findByText(/determinism labels are not available/i)).toBeTruthy();
  });

  it("is reported with the guide off too, where the badges stay on the page", async () => {
    window.history.replaceState(null, "", "/?guide=off");
    stub({ statements: 5 });
    render(panel());
    expect(await screen.findByText(/determinism labels are not available/i)).toBeTruthy();
  });

  it("says nothing when the list loads", async () => {
    stub({ statements: STATEMENTS });
    render(panel());
    await screen.findByText(STATEMENTS[0].subject);
    expect(screen.queryByText(/determinism labels are not available/i)).toBeNull();
  });
});
