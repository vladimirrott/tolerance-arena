import { ExpandableSection } from "@cloudscape-design/components";
import { useMemo } from "react";
import { BADGE_LABELS, GUIDE_LABELS, SECTION_COPY } from "./copy";
import { CLASSES, useDeterminism, useDeterminismFailure } from "./DeterminismProvider";
import { useGuide } from "./GuideProvider";

/** The guide panel that lists every statement, grouped by class, with the code it rests on. */
export function DeterminismPanel() {
  const { enabled } = useGuide();
  const statements = useDeterminism();
  const failure = useDeterminismFailure();
  const groups = useMemo(
    () =>
      CLASSES.map((cls) => ({
        cls,
        items: statements.filter((statement) => statement.class === cls),
      })).filter((group) => group.items.length > 0),
    [statements],
  );
  // The badges stay on the page with the guide off, so their absence is reported with it off too.
  if (failure !== null) {
    return (
      <p className="guide-note" role="status" data-determinism-missing>
        Determinism labels are not available ({failure}). No step is labelled as deterministic or not until
        they load.
      </p>
    );
  }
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
