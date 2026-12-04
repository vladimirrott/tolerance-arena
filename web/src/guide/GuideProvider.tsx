import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

const STORAGE_KEY = "arena.guide";

export interface GuideState {
  enabled: boolean;
  setEnabled: (value: boolean) => void;
}

const GuideContext = createContext<GuideState>({ enabled: true, setEnabled: () => {} });

function fromUrl(): boolean | null {
  try {
    const value = new URLSearchParams(window.location.search).get("guide");
    if (value === "on") return true;
    if (value === "off") return false;
  } catch {
    // A page without a readable address keeps the stored choice.
  }
  return null;
}

function fromStorage(): boolean | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    if (value === "on") return true;
    if (value === "off") return false;
  } catch {
    // Storage can be blocked. The page renders without it.
  }
  return null;
}

export function GuideProvider({ children }: { children: ReactNode }) {
  const [enabled, setEnabledState] = useState<boolean>(() => fromUrl() ?? fromStorage() ?? true);
  const setEnabled = useCallback((value: boolean) => {
    setEnabledState(value);
    try {
      window.localStorage.setItem(STORAGE_KEY, value ? "on" : "off");
    } catch {
      // The choice holds for this visit only.
    }
  }, []);
  const state = useMemo(() => ({ enabled, setEnabled }), [enabled, setEnabled]);
  return <GuideContext.Provider value={state}>{children}</GuideContext.Provider>;
}

export function useGuide(): GuideState {
  return useContext(GuideContext);
}
