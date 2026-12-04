import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, isRecord, request, stringField } from "../api/client";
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
  if (!isRecord(body) || !Array.isArray(body.statements)) {
    throw new ApiError(0, "invalid_response", "the determinism list holds no statements");
  }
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

interface DeterminismState {
  statements: readonly DeterminismStatement[];
  /** Why the labels are missing, or null while they load or when they loaded. */
  failure: string | null;
}

const DeterminismContext = createContext<DeterminismState>({ statements: [], failure: null });

function failureOf(error: unknown): string {
  if (error instanceof ApiError) return `${error.code}: ${error.message}`;
  return `request_failed: ${error instanceof Error ? error.message : String(error)}`;
}

/**
 * Loads the statements once. A failure leaves the list empty, so no badge claims anything, and
 * keeps the reason, so the page can say the labels are missing instead of going quiet.
 */
export function DeterminismProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<DeterminismState>({ statements: [], failure: null });
  useEffect(() => {
    let cancelled = false;
    request("api/v1/determinism")
      .then((body) => {
        const statements = parseStatements(body);
        if (statements.length === 0) {
          throw new ApiError(0, "no_statements", "the API stated no determinism class for any step");
        }
        if (!cancelled) setState({ statements, failure: null });
      })
      .catch((error: unknown) => {
        if (!cancelled) setState({ statements: [], failure: failureOf(error) });
      });
    return () => {
      cancelled = true;
    };
  }, []);
  return <DeterminismContext.Provider value={state}>{children}</DeterminismContext.Provider>;
}

export function useDeterminism(): readonly DeterminismStatement[] {
  return useContext(DeterminismContext).statements;
}

export function useDeterminismFailure(): string | null {
  return useContext(DeterminismContext).failure;
}
