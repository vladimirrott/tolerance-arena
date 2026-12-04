import { Popover, Toggle } from "@cloudscape-design/components";
import type { ReactNode } from "react";
import {
  GUIDE_IDEA,
  GUIDE_LABELS,
  GUIDE_STEPS,
  SECTION_COPY,
  termDefinition,
  type SectionId,
} from "./copy";
import { useGuide } from "./GuideProvider";

export function GuideToggle() {
  const { enabled, setEnabled } = useGuide();
  return (
    <Toggle
      checked={enabled}
      onChange={({ detail }) => setEnabled(detail.checked)}
      ariaLabel="Guide"
    >
      {GUIDE_LABELS.toggle}: {enabled ? "on" : "off"}
    </Toggle>
  );
}

/** The help block of one section. It renders nothing while the guide is off. */
export function SectionHelp({ id }: { id: SectionId }) {
  const { enabled } = useGuide();
  if (!enabled) return null;
  const copy = SECTION_COPY[id];
  return (
    <aside className="guide-help" data-guide-section={id} aria-label="Guide">
      <p>
        <strong>What this is.</strong> {copy.what}
      </p>
      <p>
        <strong>Next.</strong> {copy.next}
      </p>
      <p>
        <strong>How to read it.</strong> {copy.read}
      </p>
      {copy.scope && (
        <p className="guide-scope">
          <strong>Not checked.</strong> {copy.scope}
        </p>
      )}
    </aside>
  );
}

/** A defined term. It opens its definition on click or Enter while the guide is on. */
export function Term({ name, children }: { name: string; children: ReactNode }) {
  const { enabled } = useGuide();
  const definition = termDefinition(name);
  if (!enabled || definition === undefined) return <>{children}</>;
  return (
    <Popover
      triggerType="text"
      size="medium"
      dismissButton={false}
      content={definition}
      header={name}
    >
      <span className="guide-term">{children}</span>
    </Popover>
  );
}

/** The first-run strip: the idea in one sentence and the three steps. */
export function IntroStrip() {
  const { enabled } = useGuide();
  if (!enabled) return null;
  return (
    <section className="guide-intro" aria-label={GUIDE_LABELS.introTitle}>
      <p className="guide-idea">{GUIDE_IDEA}</p>
      <ol className="guide-steps">
        {GUIDE_STEPS.map((step) => (
          <li key={step.title}>
            <strong>{step.title}.</strong> <span>{step.text}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}
