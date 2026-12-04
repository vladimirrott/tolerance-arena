import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { isRecord, request, stringField } from "../api/client";
import { BADGE_LABELS } from "./copy";

export type DeterminismClass = keyof typeof BADGE_LABELS;

export interface DeterminismStatement {
  id: string;
  subject: string;
  class: DeterminismClass;
  reason: string;
  sources: { file: string; snippet: string }[];
}

export const CLASSES = Object.keys(BADGE_LABELS) as DeterminismClass[];

function parseStatements(body: unknown): DeterminismStatement[] {
  if (!isRecord(body) || !Array.isArray(body.statements)) return [];
  const out: DeterminismStatement[] = [];
  for (const raw of body.statements) {
    if (!isRecord(raw)) continue;
    const cls = raw.class;
    if (typeof cls !== "string" || !CLASSES.includes(cls as DeterminismClass)) continue;
    try {
      out.push({
        id: stringField(raw, "id"),
        subject: stringField(raw, "subject"),
        class: cls as DeterminismClass,
        reason: stringField(raw, "reason"),
        sources: Array.isArray(raw.sources)
          ? raw.sources.filter(isRecord).map((source) => ({
              file: String(source.file ?? ""),
              snippet: String(source.snippet ?? ""),
            }))
          : [],
      });
    } catch {
      // A malformed statement is dropped, never shown half-formed.
    }
  }
  return out;
}

const DeterminismContext = createContext<readonly DeterminismStatement[]>([]);

/** Loads the statements once. A failure leaves the list empty, so no badge claims anything. */
export function DeterminismProvider({ children }: { children: ReactNode }) {
  const [statements, setStatements] = useState<readonly DeterminismStatement[]>([]);
  useEffect(() => {
    let cancelled = false;
    request("api/v1/determinism")
      .then((body) => {
        if (!cancelled) setStatements(parseStatements(body));
      })
      .catch(() => {
        if (!cancelled) setStatements([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);
  return <DeterminismContext.Provider value={statements}>{children}</DeterminismContext.Provider>;
}

export function useDeterminism(): readonly DeterminismStatement[] {
  return useContext(DeterminismContext);
}
