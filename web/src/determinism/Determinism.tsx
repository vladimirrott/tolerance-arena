import { ExpandableSection } from "@cloudscape-design/components";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { isRecord, request, stringField } from "../api/client";
import { BADGE_LABELS, GUIDE_LABELS, SECTION_COPY } from "../guide/copy";
import { useGuide } from "../guide/Guide";

export type DeterminismClass = keyof typeof BADGE_LABELS;

export interface DeterminismStatement {
  id: string;
  subject: string;
  class: DeterminismClass;
  reason: string;
  sources: { file: string; snippet: string }[];
}

const CLASSES = Object.keys(BADGE_LABELS) as DeterminismClass[];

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

/** One badge and its one-line reason, both read from the statement the API states for `id`. */
export function DeterminismBadge({ id }: { id: string }) {
  const statement = useDeterminism().find((entry) => entry.id === id);
  if (!statement) return null;
  return (
    <span className="det" data-determinism={statement.class} data-determinism-id={id}>
      <span className={`det-badge det-badge-${statement.class}`}>{BADGE_LABELS[statement.class]}</span>
      <span className="det-reason">{statement.reason}</span>
    </span>
  );
}

/** The guide panel that lists every statement, grouped by class, with the code it rests on. */
export function DeterminismPanel() {
  const { enabled } = useGuide();
  const statements = useDeterminism();
  const groups = useMemo(
    () =>
      CLASSES.map((cls) => ({
        cls,
        items: statements.filter((statement) => statement.class === cls),
      })).filter((group) => group.items.length > 0),
    [statements],
  );
  if (!enabled || statements.length === 0) return null;
  return (
    <section className="guide-determinism" data-determinism-panel aria-label={GUIDE_LABELS.determinismTitle}>
      <ExpandableSection headerText={GUIDE_LABELS.determinismTitle} variant="footer">
        <p className="guide-note">{SECTION_COPY["determinism.panel"].what}</p>
        <p className="guide-note">{GUIDE_LABELS.determinismIntro}</p>
        {groups.map((group) => (
          <div key={group.cls} className="det-group">
            <h3>
              <span className={`det-badge det-badge-${group.cls}`}>{BADGE_LABELS[group.cls]}</span>
            </h3>
            <ul>
              {group.items.map((statement) => (
                <li key={statement.id}>
                  <strong>{statement.subject}</strong>
                  <span>{statement.reason}</span>
                  <small>
                    {statement.sources.map((source) => `${source.file}`).join(", ")}
                  </small>
                </li>
              ))}
            </ul>
          </div>
        ))}
        <p className="guide-note">{SECTION_COPY["determinism.panel"].read}</p>
      </ExpandableSection>
    </section>
  );
}
