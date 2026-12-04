import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SECTION_COPY, SECTION_IDS, TERMS, GUIDE_STEPS, GUIDE_IDEA } from "../src/guide/copy";
import { GuideToggle, SectionHelp, Term } from "../src/guide/Guide";
import { GuideProvider, useGuide } from "../src/guide/GuideProvider";

const KEY = "arena.guide";

function Probe() {
  const guide = useGuide();
  return <span data-testid="state">{guide.enabled ? "on" : "off"}</span>;
}

function setUrl(search: string) {
  window.history.replaceState(null, "", `/${search}`);
}

beforeEach(() => {
  window.localStorage.clear();
  setUrl("");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("the guide switch", () => {
  it("starts on for a first visit", () => {
    render(
      <GuideProvider>
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("on");
  });

  it("remembers the choice per viewer", () => {
    const first = render(
      <GuideProvider>
        <GuideToggle />
        <Probe />
      </GuideProvider>,
    );
    fireEvent.click(screen.getByRole("checkbox", { name: /guide/i }));
    expect(screen.getByTestId("state").textContent).toBe("off");
    expect(window.localStorage.getItem(KEY)).toBe("off");
    first.unmount();
    render(
      <GuideProvider>
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("off");
  });

  it("lets the address override the stored choice, both ways", () => {
    window.localStorage.setItem(KEY, "on");
    setUrl("?guide=off");
    const off = render(
      <GuideProvider>
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("off");
    off.unmount();
    window.localStorage.setItem(KEY, "off");
    setUrl("?guide=on");
    render(
      <GuideProvider>
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("on");
  });

  it("ignores an address value it does not know", () => {
    setUrl("?guide=maybe");
    render(
      <GuideProvider>
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("on");
  });

  it("renders and toggles when storage throws on read and on write", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    render(
      <GuideProvider>
        <GuideToggle />
        <Probe />
      </GuideProvider>,
    );
    expect(screen.getByTestId("state").textContent).toBe("on");
    fireEvent.click(screen.getByRole("checkbox", { name: /guide/i }));
    expect(screen.getByTestId("state").textContent).toBe("off");
  });
});

describe("the help blocks and terms", () => {
  it("shows a help block only while the guide is on", () => {
    const view = render(
      <GuideProvider>
        <GuideToggle />
        <SectionHelp id="analyze.choose" />
      </GuideProvider>,
    );
    expect(screen.getByText(SECTION_COPY["analyze.choose"].what)).toBeTruthy();
    expect(screen.getByText(SECTION_COPY["analyze.choose"].next, { exact: false })).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /guide/i }));
    expect(screen.queryByText(SECTION_COPY["analyze.choose"].what)).toBeNull();
    view.unmount();
  });

  it("keeps the help closed behind a one-line summary and leaves what was not checked on the page", () => {
    render(
      <GuideProvider>
        <SectionHelp id="results.verdict" />
      </GuideProvider>,
    );
    const details = document.querySelector("details.guide-more") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(details.querySelector("summary")!.textContent).toBe("About this section");
    expect(details.textContent).toContain(SECTION_COPY["results.verdict"].what);
    expect(details.textContent).toContain(SECTION_COPY["results.verdict"].read);
    const scope = document.querySelector(".guide-scope") as HTMLElement;
    expect(scope.textContent).toContain("Not checked.");
    expect(details.contains(scope)).toBe(false);
  });

  it("closes the explanation of a section without a scope line to the summary alone", () => {
    render(
      <GuideProvider>
        <SectionHelp id="analyze.choose" />
      </GuideProvider>,
    );
    expect(document.querySelector(".guide-scope")).toBeNull();
    expect(document.querySelector("details.guide-more")).not.toBeNull();
  });

  it("names the toggle by its visible words, so the label and the name agree", () => {
    render(
      <GuideProvider>
        <GuideToggle />
      </GuideProvider>,
    );
    const toggle = screen.getByRole("checkbox", { name: /guide/i });
    expect(toggle.getAttribute("aria-label")).toBeNull();
    expect(screen.getByText(/Guide: on/)).toBeTruthy();
  });

  it("shows the scope of a result section", () => {
    render(
      <GuideProvider>
        <SectionHelp id="results.verdict" />
      </GuideProvider>,
    );
    expect(screen.getByText(SECTION_COPY["results.verdict"].scope as string, { exact: false })).toBeTruthy();
  });

  it("defines a term inline when the guide is on and prints plain text when it is off", () => {
    setUrl("?guide=on");
    const on = render(
      <GuideProvider>
        <Term name="pose">pose</Term>
      </GuideProvider>,
    );
    expect(screen.getByRole("button", { name: /pose/i })).toBeTruthy();
    on.unmount();
    setUrl("?guide=off");
    render(
      <GuideProvider>
        <Term name="pose">pose</Term>
      </GuideProvider>,
    );
    expect(screen.queryByRole("button", { name: /pose/i })).toBeNull();
    expect(screen.getByText("pose")).toBeTruthy();
  });
});

describe("the copy module", () => {
  it("has copy for every section, with scope on every section that shows a result", () => {
    for (const id of SECTION_IDS) {
      const copy = SECTION_COPY[id];
      expect(copy, id).toBeTruthy();
      expect(copy.what.length, id).toBeGreaterThan(10);
      expect(copy.next.length, id).toBeGreaterThan(10);
      expect(copy.read.length, id).toBeGreaterThan(10);
    }
    for (const id of [
      "results.verdict",
      "results.map",
      "results.scene",
      "results.findings",
      "results.replay",
      "adversary.needle",
      "analyze.analysis",
    ] as const) {
      expect(SECTION_COPY[id].scope, id).toBeTruthy();
    }
  });

  it("defines the eleven terms the owner named", () => {
    const names = TERMS.map((entry) => entry.term);
    for (const expected of [
      "pose",
      "gap",
      "requirement",
      "sweep",
      "search",
      "replay",
      "witness points",
      "gap map",
      "verdict",
      "seed",
      "budget",
    ]) {
      expect(names).toContain(expected);
    }
  });

  it("carries three steps and the one-sentence idea", () => {
    expect(GUIDE_STEPS).toHaveLength(3);
    expect(GUIDE_IDEA).toMatch(/verifier/);
    expect(GUIDE_IDEA).toMatch(/analyst/);
    expect(GUIDE_IDEA).toMatch(/kernel/);
  });

  it("holds no digit, no em dash and no en dash", () => {
    const all = JSON.stringify([SECTION_COPY, TERMS, GUIDE_STEPS, GUIDE_IDEA]);
    expect(all.replaceAll("3D", "")).not.toMatch(/[0-9]/);
    expect(all).not.toMatch(/[–—]/);
  });
});
