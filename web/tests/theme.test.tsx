import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const cloudscape = vi.hoisted(() => ({
  applyMode: vi.fn(),
  applyDensity: vi.fn(),
}));
const theming = vi.hoisted(() => ({
  applyTheme: vi.fn(() => ({ reset: vi.fn() })),
}));

vi.mock("@cloudscape-design/global-styles", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, applyMode: cloudscape.applyMode, applyDensity: cloudscape.applyDensity };
});
vi.mock("@cloudscape-design/components/theming", () => ({
  applyTheme: theming.applyTheme,
}));

import { useTheme } from "../src/theme/useTheme";

type Listener = (event: MediaQueryListEvent) => void;

function installMatchMedia(initial: boolean) {
  let matches = initial;
  const listeners = new Set<Listener>();
  const mql = {
    get matches() {
      return matches;
    },
    media: "(prefers-color-scheme: light)",
    onchange: null,
    addEventListener: (_type: string, listener: Listener) => listeners.add(listener),
    removeEventListener: (_type: string, listener: Listener) => listeners.delete(listener),
    addListener: (listener: Listener) => listeners.add(listener),
    removeListener: (listener: Listener) => listeners.delete(listener),
    dispatchEvent: vi.fn(),
  };
  window.matchMedia = vi.fn().mockReturnValue(mql);
  return {
    set(value: boolean) {
      matches = value;
      for (const listener of listeners) {
        listener({ matches: value } as MediaQueryListEvent);
      }
    },
  };
}

describe("useTheme", () => {
  beforeEach(() => {
    document.documentElement.dataset.theme = "";
    cloudscape.applyMode.mockClear();
    cloudscape.applyDensity.mockClear();
    theming.applyTheme.mockClear();
  });

  afterEach(() => {
    cleanup();
    document.documentElement.dataset.theme = "dark";
  });

  it("starts dark when the system has no light preference", () => {
    installMatchMedia(false);
    const { result } = renderHook(() => useTheme());
    expect(result.current.mode).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("starts light when the system prefers light", () => {
    installMatchMedia(true);
    const { result } = renderHook(() => useTheme());
    expect(result.current.mode).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("follows a system change until the user chooses", () => {
    const media = installMatchMedia(false);
    const { result } = renderHook(() => useTheme());
    act(() => media.set(true));
    expect(result.current.mode).toBe("light");
    act(() => result.current.toggle());
    expect(result.current.mode).toBe("dark");
    act(() => media.set(false));
    expect(result.current.mode).toBe("dark");
  });

  it("applies the Cloudscape mode, density and Plex font tokens", () => {
    installMatchMedia(false);
    renderHook(() => useTheme());
    expect(cloudscape.applyMode).toHaveBeenCalledWith("dark");
    expect(cloudscape.applyDensity).toHaveBeenCalledWith("comfortable");
    const calls = theming.applyTheme.mock.calls as unknown as unknown[][];
    const themeArg = calls[0][0] as { theme: { tokens: Record<string, string> } };
    expect(themeArg.theme.tokens.fontFamilyBase).toContain("IBM Plex Sans");
    expect(themeArg.theme.tokens.fontFamilyMonospace).toContain("IBM Plex Mono");
  });
});