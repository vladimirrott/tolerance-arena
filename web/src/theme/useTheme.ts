import {
  applyDensity,
  applyMode,
  Density,
  Mode,
} from "@cloudscape-design/global-styles";
import { applyTheme } from "@cloudscape-design/components/theming";
import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "dark" | "light";

const FONT_BASE = '"IBM Plex Sans", "Helvetica Neue", Arial, sans-serif';
const FONT_MONO = '"IBM Plex Mono", "Courier New", monospace';
const LIGHT_QUERY = "(prefers-color-scheme: light)";

function systemMode(): ThemeMode {
  if (typeof window === "undefined" || !window.matchMedia) return "dark";
  return window.matchMedia(LIGHT_QUERY).matches ? "light" : "dark";
}

export interface ThemeState {
  mode: ThemeMode;
  followsSystem: boolean;
  toggle: () => void;
}

/** Dark by default; follow the system until the user chooses a mode. */
export function useTheme(): ThemeState {
  const [mode, setMode] = useState<ThemeMode>(systemMode);
  const [followsSystem, setFollowsSystem] = useState(true);

  useEffect(() => {
    const applied = applyTheme({
      theme: {
        tokens: {
          fontFamilyBase: FONT_BASE,
          fontFamilyMonospace: FONT_MONO,
          colorBackgroundLayoutMain: "var(--color-background)",
          colorBackgroundHomeHeader: "var(--color-surface)",
          colorBackgroundContainerContent: "var(--color-surface)",
          colorBackgroundContainerHeader: "var(--color-surface)",
          colorTextBodyDefault: "var(--color-text)",
          colorTextHeadingDefault: "var(--color-text)",
          colorBorderDividerDefault: "var(--color-border)",
          colorBackgroundButtonNormalDefault: "var(--color-surface)",
          colorBackgroundButtonNormalHover: "var(--color-background)",
          colorBackgroundButtonNormalActive: "var(--color-background)",
          colorBorderButtonNormalDefault: "var(--color-border)",
          colorBorderButtonNormalHover: "var(--color-border)",
          colorBorderButtonNormalActive: "var(--color-border)",
          colorTextButtonNormalDefault: "var(--color-text)",
          colorTextButtonNormalHover: "var(--color-text)",
          colorTextButtonNormalActive: "var(--color-text)",
          colorBackgroundButtonNormalDisabled: "var(--color-surface)",
          colorBackgroundButtonPrimaryDisabled: "var(--color-surface)",
          colorBackgroundControlDisabled: "var(--color-surface)",
          colorBackgroundInputDisabled: "var(--color-surface)",
          colorBackgroundButtonLinkDisabled: "var(--color-surface)",
          colorBorderButtonNormalDisabled: "var(--color-border)",
          colorBorderButtonPrimaryDisabled: "var(--color-border)",
          colorTextButtonNormalDisabled: "var(--color-text-muted)",
          colorTextButtonPrimaryDisabled: "var(--color-text-muted)",
          colorBackgroundButtonPrimaryDefault: "var(--color-gap)",
          colorBackgroundButtonPrimaryHover: "var(--color-gap)",
          colorBackgroundButtonPrimaryActive: "var(--color-gap)",
          colorTextButtonPrimaryDefault: "var(--color-on-signal)",
          colorTextButtonPrimaryHover: "var(--color-on-signal)",
          colorTextButtonPrimaryActive: "var(--color-on-signal)",
          colorBorderButtonPrimaryDefault: "var(--color-gap)",
          colorBorderButtonPrimaryHover: "var(--color-gap)",
          colorBorderButtonPrimaryActive: "var(--color-gap)",
        },
      },
      baseThemeId: "visual-refresh",
    });
    return () => applied.reset();
  }, []);

  useEffect(() => {
    applyMode(mode === "dark" ? Mode.Dark : Mode.Light);
    applyDensity(Density.Comfortable);
    document.documentElement.dataset.theme = mode;
  }, [mode]);

  useEffect(() => {
    if (!followsSystem || typeof window === "undefined" || !window.matchMedia) return;
    const query = window.matchMedia(LIGHT_QUERY);
    const onChange = (event: MediaQueryListEvent) => {
      setMode(event.matches ? "light" : "dark");
    };
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [followsSystem]);

  const toggle = useCallback(() => {
    setFollowsSystem(false);
    setMode((current) => (current === "dark" ? "light" : "dark"));
  }, []);

  return { mode, followsSystem, toggle };
}