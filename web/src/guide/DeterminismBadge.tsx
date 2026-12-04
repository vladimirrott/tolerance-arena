import { BADGE_LABELS } from "./copy";
import { useDeterminism } from "./DeterminismProvider";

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
