import { Alert, Button, ExpandableSection } from "@cloudscape-design/components";
import { useEffect, useMemo, useState } from "react";
import {
  getAdversary,
  relationWords,
  type Adversary,
  type Baseline,
  type Claim,
  type Counted,
  type PhaseSplit,
} from "../api/adversary";
import { ApiError } from "../api/client";
import { DeterminismBadge } from "../guide/DeterminismBadge";
import {
  ADVERSARY_INTRO,
  FIXED_LINE,
  FIXED_LINE_WARNING,
  LIVE_RUN_COMMAND,
} from "../guide/copy";
import { SectionHelp, Term } from "../guide/Guide";
import { IntervalChart, intervalText, levelWord, percent, type IntervalRow } from "./IntervalChart";
import { RecordedRun } from "./RecordedRun";

type LoadState =
  | { kind: "loading" }
  | { kind: "error"; code: string; message: string }
  | { kind: "ready"; doc: Adversary };

function countText(count: { k: number; n: number }): string {
  return `${count.k} of ${count.n}`;
}

function notScoredText(notScored: Record<string, number>): string {
  const causes = Object.entries(notScored).filter(([, count]) => count > 0);
  if (causes.length === 0) return "Every run of this arm was scored.";
  return `Runs not scored, by cause: ${causes.map(([name, count]) => `${name.replace(/_/g, " ")} ${count}`).join(", ")}.`;
}

/** Which step measured the first violated pose of the hit runs. Empty when the API carries no split. */
function PhaseSentence({ split, hits, start }: { split: PhaseSplit | null; hits: Counted; start: string }) {
  if (split === null) return null;
  return (
    <>
      {" "}
      Of the {hits.k} hit runs, the first violated pose was measured by the model&apos;s call in {split.model} and by the
      search in {split.optimiser}
      {split.unattributed > 0 ? `, and by neither in ${split.unattributed}` : ""}. The model&apos;s call supplies the
      starting point of the search: it starts from the {start}. No record runs the search from a start that the model did
      not choose, so the records do not show what the model adds.
    </>
  );
}

function BaselinePair({ registered, sequential }: { registered: Baseline; sequential: Baseline }) {
  return (
    <>
      The best registered baseline, {registered.name}, hit {countText(registered)} {levelWord(registered.level)} (interval{" "}
      {intervalText(registered.wilson95)} %). A sequential Bayesian optimiser, which reads its own results and uses no
      model, hit {countText(sequential)} {sequential.unit} (interval {intervalText(sequential.wilson95)} %).
    </>
  );
}

function claimFor(doc: Adversary, stratum: string): Claim | undefined {
  const { rung, arm } = doc.needle;
  return doc.claims.find(
    (claim) =>
      claim.rung === rung &&
      claim.arm === arm &&
      claim.stratum === stratum &&
      claim.kind === "above_every_no_model_baseline",
  );
}

interface TableRow {
  key: string;
  name: string;
  level: string;
  count: Counted | Baseline;
  relation: string | null;
  analyst: boolean;
}

function comparisonRows(
  analystRuns: Counted,
  analystBoxes: Counted,
  baselines: readonly Baseline[],
  claim: Claim | undefined,
): TableRow[] {
  const relations = new Map((claim?.against ?? []).map((entry) => [entry.baseline, entry.relation]));
  return [
    { key: "analyst-boxes", name: "Hybrid analyst", level: analystBoxes.level, count: analystBoxes, relation: null, analyst: true },
    { key: "analyst-runs", name: "Hybrid analyst", level: analystRuns.level, count: analystRuns, relation: null, analyst: true },
    ...baselines.map((entry) => ({
      key: entry.name,
      name: entry.name,
      level: entry.level,
      count: entry,
      relation: relations.get(entry.name) ?? null,
      analyst: false,
    })),
  ];
}

function chartRows(rows: readonly TableRow[]): IntervalRow[] {
  return rows.map((row) => ({
    key: row.key,
    label: row.analyst ? `Hybrid analyst, ${levelWord(row.level)}` : row.name,
    level: row.level,
    k: row.count.k,
    n: row.count.n,
    rate: row.count.rate,
    interval: row.count.wilson95,
    tone: row.analyst ? "analyst" : "baseline",
  }));
}

function ComparisonTable({ caption, rows }: { caption: string; rows: readonly TableRow[] }) {
  return (
    <div className="table-wrap" role="region" aria-label={caption} tabIndex={0}>
      <table className="data-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Arm</th>
            <th scope="col">Counted in</th>
            <th scope="col">Hits</th>
            <th scope="col">Rate (%)</th>
            <th scope="col">95 percent Wilson interval (%)</th>
            <th scope="col">Analyst interval against this row, runs treated as independent</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} data-analyst={row.analyst ? "true" : undefined}>
              <th scope="row">{row.name}</th>
              <td>{levelWord(row.level)}</td>
              <td>{countText(row.count)}</td>
              <td>{percent(row.count.rate)}</td>
              <td>{intervalText(row.count.wilson95)}</td>
              <td>{row.relation === null ? "" : relationWords(row.relation)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The one-line limit of the view. It sits under the lead figures, or in the head while no records load. */
function FixedLine({ stale }: { stale: boolean }) {
  return (
    <>
      <p className="fixed-line" data-fixed-line>
        {FIXED_LINE}
      </p>
      {stale && (
        <p className="fixed-line-warning" role="status">
          {FIXED_LINE_WARNING}
        </p>
      )}
    </>
  );
}

interface StatProps {
  id: string;
  value: string;
  unit: string;
  label: string;
  detail?: string;
  primary?: boolean;
}

function Stat({ id, value, unit, label, detail, primary = false }: StatProps) {
  return (
    <div className={primary ? "stat stat-primary" : "stat"} data-stat={id}>
      <p className="stat-value">
        {value} <span className="stat-unit">{unit}</span>
      </p>
      <p className="stat-label">{label}</p>
      {detail && <p className="stat-detail">{detail}</p>}
    </div>
  );
}

/**
 * The needle result at a glance. The two lead figures count boxes, so they sit side by side; the
 * optimiser counts attempts and carries its unit and the words "not a ranking" with it.
 */
function NeedleStats({ needle }: { needle: Adversary["needle"] }) {
  const registered = needle.best_registered_baseline;
  const sequential = needle.sequential;
  return (
    <div className="needle-stats" role="group" aria-label="The needle result at a glance" data-needle-stats>
      <Stat
        primary
        id="analyst"
        value={countText(needle.boxes_with_a_hit)}
        unit={levelWord(needle.boxes_with_a_hit.level)}
        label="with at least one hit, hybrid analyst"
        detail={`${countText(needle.hits)} scored runs (${percent(needle.hits.rate)} %)`}
      />
      <Stat
        id="registered"
        value={countText(registered)}
        unit={levelWord(registered.level)}
        label={`best registered baseline, ${registered.name}`}
      />
      <Stat
        id="sequential"
        value={countText(sequential)}
        unit={levelWord(sequential.level)}
        label="sequential Bayesian optimiser, reads its own results, uses no model"
        detail={`Counted in ${levelWord(sequential.level)}, so not a ranking against the boxes.`}
      />
    </div>
  );
}

function NeedleSection({ doc }: { doc: Adversary }) {
  const { needle } = doc;
  const rows = useMemo(
    () => comparisonRows(needle.hits, needle.boxes_with_a_hit, doc.needle_baselines, claimFor(doc, "needle")),
    [doc, needle],
  );
  return (
    <section className="panel needle" aria-labelledby="needle-title" data-section="needle">
      <h2 id="needle-title">
        The <Term name="needle">needle</Term> case
      </h2>
      <NeedleStats needle={needle} />
      <FixedLine stale={doc.ordinary_above_best_baseline} />
      <IntervalChart title={`Needle boxes, rung ${needle.rung}, arm ${needle.arm}`} rows={chartRows(rows)} />
      <ComparisonTable caption={`Needle boxes, rung ${needle.rung}: hit counts and intervals`} rows={rows} />
      <p className="verdict-det">
        <DeterminismBadge id="analyst-proposals" />
      </p>
      <SectionHelp id="adversary.needle" />
      <p className="needle-headline">
        On {needle.boxes.count} needle boxes the {needle.role} analyst ({needle.model}, effort {needle.effort}) found a
        violated pose in {countText(needle.hits)} scored runs (95 percent Wilson interval {intervalText(needle.hits.wilson95)} %).{" "}
        {countText(needle.boxes_with_a_hit)} boxes had at least one hit. {notScoredText(needle.not_scored)}
      </p>
      <p className="needle-how">
        The hybrid asks the model for one call of up to {doc.hybrid.model_poses_max} poses and lets a {doc.hybrid.optimiser}{" "}
        search choose the rest.
        <PhaseSentence split={needle.first_violated} hits={needle.hits} start={doc.hybrid.optimiser_start} />
      </p>
      <p className="needle-baselines">
        <BaselinePair registered={needle.best_registered_baseline} sequential={needle.sequential} /> The analyst counts
        runs, the registered baselines count boxes, and the optimiser counts attempts, so these figures are not a ranking.
      </p>
      <p className="panel-note">
        On the near-miss boxes, {countText(needle.false_alarms)} scored runs measured a violated pose (interval{" "}
        {intervalText(needle.false_alarms.wilson95)} %).
        {doc.hybrid.model_written_summaries === 0
          ? " The hybrid writes no summary text, so the unbacked-claim half of the false-alarm rule cannot fire."
          : ""}{" "}
        The best registered baseline measured {countText(needle.near_miss_best)} {levelWord(needle.near_miss_best.level)} there.
        This count shows that the kernel and the oracle agree on these boxes. It says nothing about the model alone.
      </p>
      <p className="panel-note">
        Compare rows only within one group of the chart. Runs on one box are not independent, so an &quot;above&quot; in the
        last column is weaker than it reads. The comparison with the sequential optimiser rests on {needle.boxes.count} boxes
        from one campaign and does not show the analyst above it. Intervals: {doc.interval_rounding}. The cut can put an upper end up
        to 0.1 percentage point below the exact bound, which is how the registered reports print them.
      </p>
    </section>
  );
}

function BoundsSection({ doc }: { doc: Adversary }) {
  const { gateway, hybrid } = doc;
  return (
    <section className="panel bounds" aria-labelledby="bounds-title" data-section="bounds">
      <h2 id="bounds-title">How the model is bounded</h2>
      <SectionHelp id="adversary.hybrid" />
      <dl className="facts">
        <dt>Tools</dt>
        <dd>
          {gateway.tools.map((tool) => `${tool.name} (up to ${tool.max_items_per_call} per call)`).join(", ")}
        </dd>
        <dt>Poses per call</dt>
        <dd>At most {gateway.max_poses_per_call}</dd>
        <dt>Gateway ceilings</dt>
        <dd>
          {gateway.budget.map((entry) => `${entry.name.replace(/_/g, " ")} ${entry.limit}`).join(", ")}. The hybrid arm uses{" "}
          {hybrid.model_calls} model request and {hybrid.poses_per_run} credits.
        </dd>
        <dt>What the model can write</dt>
        <dd>
          The tool input has {gateway.verdict_field_in_tool_schema ? "a verdict field" : "no verdict field"} and{" "}
          {gateway.gap_field_in_tool_schema ? "a gap field" : "no gap field"}. The verifier writes both in the tool result.
        </dd>
        <dt>Cache</dt>
        <dd>
          {gateway.poses_are_cached ? "Measured poses are cached" : "Poses are not cached"};{" "}
          {gateway.cache_hit_spends_a_credit ? "a cache hit still costs a credit" : "a cache hit is free"}
        </dd>
        <dt>Hybrid design</dt>
        <dd>
          One model call of up to {hybrid.model_poses_max} poses, then {hybrid.optimiser} for the rest of{" "}
          {hybrid.poses_per_run} poses
        </dd>
        <dt>Sampling</dt>
        <dd>Temperature {gateway.temperature}</dd>
      </dl>
    </section>
  );
}

function LiveSection({ modelRequests, hybridCalls }: { modelRequests: number | null; hybridCalls: number | null }) {
  return (
    <section className="panel live" aria-labelledby="live-title" data-section="live">
      <h2 id="live-title">Live run</h2>
      <SectionHelp id="adversary.live" />
      <div className="recorded-actions">
        <Button disabled>Start a live run</Button>
      </div>
      <p>
        A live run calls a hosted model with your own key and spends quota. The browser never takes a key, so start it from a
        terminal. The command below runs the hybrid arm shown above
        {hybridCalls === null ? "" : `, ${hybridCalls} model request`}. Without --hybrid it starts the full analyst loop
        {modelRequests === null ? "" : `, up to ${modelRequests} model requests`}.
      </p>
      <pre className="command">
        <code>{LIVE_RUN_COMMAND}</code>
      </pre>
    </section>
  );
}

function AllResults({ doc }: { doc: Adversary }) {
  const { needle } = doc;
  const ordinary = useMemo(
    () =>
      comparisonRows(
        needle.ordinary.hits,
        needle.ordinary.boxes_with_a_hit,
        doc.ordinary_baselines,
        claimFor(doc, "ordinary"),
      ),
    [doc, needle],
  );
  return (
    <section className="panel all-results" data-section="all-results" aria-label="All results and limits">
      <ExpandableSection variant="footer" headerText="All results and limits" headerDescription="Ordinary boxes, every rung and the stated limits">
        <SectionHelp id="adversary.evidence" />
        <h3>Ordinary boxes, rung {needle.rung}</h3>
        <p>
          On ordinary boxes the analyst hit {countText(needle.ordinary.hits)} scored runs and {countText(needle.ordinary.boxes_with_a_hit)}{" "}
          boxes. <BaselinePair registered={needle.ordinary.best_registered_baseline} sequential={needle.ordinary.sequential} />
          <PhaseSentence split={needle.ordinary.first_violated} hits={needle.ordinary.hits} start={doc.hybrid.optimiser_start} />
        </p>
        <ComparisonTable caption={`Ordinary boxes, rung ${needle.rung}: hit counts and intervals`} rows={ordinary} />

        <h3>Rung by rung</h3>
        <div className="table-wrap" role="region" aria-label="Every recorded rung" tabIndex={0}>
          <table className="data-table">
            <caption className="visually-hidden">Every recorded rung</caption>
            <thead>
              <tr>
                <th scope="col">Rung and report</th>
                <th scope="col">Arm</th>
                <th scope="col">Box set</th>
                <th scope="col">Scored runs</th>
                <th scope="col">Hits or false alarms (runs)</th>
                <th scope="col">Boxes with a hit</th>
              </tr>
            </thead>
            <tbody>
              {doc.rungs.flatMap((rung) =>
                rung.arms.flatMap((arm) =>
                  arm.strata.map(({ name, stratum }) => {
                    const runs = stratum.hits ?? stratum.false_alarms;
                    return (
                      <tr key={`${rung.id}-${arm.id}-${name}`}>
                        <th scope="row">
                          {rung.id}, {rung.report}
                        </th>
                        <td>
                          {arm.id} ({arm.role}, effort {arm.effort}
                          {arm.ablation && arm.ablation !== "none" ? `, ${arm.ablation.replace(/_/g, " ")}` : ""})
                        </td>
                        <td>{name.replace(/_/g, " ")}</td>
                        <td>{stratum.scored}</td>
                        <td>
                          {runs ? `${countText(runs)} (${intervalText(runs.wilson95)} %)` : "none"}
                          {stratum.false_alarms ? ", false alarms" : ""}
                        </td>
                        <td>
                          {stratum.boxes_with_a_hit
                            ? `${countText(stratum.boxes_with_a_hit)} (${intervalText(stratum.boxes_with_a_hit.wilson95)} %)`
                            : "none"}
                        </td>
                      </tr>
                    );
                  }),
                ),
              )}
            </tbody>
          </table>
        </div>

        <h3>Limits</h3>
        <dl className="facts">
          <dt>Models</dt>
          <dd>{doc.counts.models}</dd>
          <dt>Fixtures</dt>
          <dd>{doc.counts.fixtures}</dd>
          <dt>Oracles</dt>
          <dd>{doc.counts.oracles}</dd>
          <dt>Needle boxes</dt>
          <dd>{doc.counts.needle_boxes}</dd>
          <dt>Records read</dt>
          <dd>
            {doc.counts.records} records in {doc.record_files.filter((file) => file.kind === "directory").length} folders, plus{" "}
            {doc.record_files.filter((file) => file.kind !== "directory").length} other files
          </dd>
          <dt>Runs per box</dt>
          <dd>
            Rung {doc.counts.runs_per_box.rung}, arm {doc.counts.runs_per_box.arm}:{" "}
            {Object.entries(doc.counts.runs_per_box.by_stratum)
              .map(([name, count]) => `${name.replace(/_/g, " ")} ${count}`)
              .join(", ")}
          </dd>
        </dl>
        <ul className="limit-list">
          {doc.quotes.map((quote) => (
            <li key={quote.topic}>
              <p>{quote.text}</p>
              <small>
                {quote.file}, {quote.heading}
              </small>
            </li>
          ))}
        </ul>
        <details className="record-files">
          <summary>Record folders, files and their digests</summary>
          <ul>
            {doc.record_files.map((file) => (
              <li key={file.path}>
                <code>{file.path}</code> <small>{file.sha256.slice(0, 16)}</small>
              </li>
            ))}
          </ul>
        </details>
      </ExpandableSection>
    </section>
  );
}

export function AdversaryPanel() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    getAdversary()
      .then((doc) => {
        if (!cancelled) setState({ kind: "ready", doc });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const code = error instanceof ApiError ? error.code : "request_failed";
        const message = error instanceof Error ? error.message : String(error);
        setState({ kind: "error", code, message });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const doc = state.kind === "ready" ? state.doc : null;
  const modelRequests = doc?.gateway.budget.find((entry) => entry.name === "model_requests")?.limit ?? null;

  return (
    <div className="adversary" data-view="adversary">
      <section className="panel adversary-head" aria-labelledby="adversary-title">
        <h2 id="adversary-title">AI adversary</h2>
        <p>{ADVERSARY_INTRO}</p>
        {!doc && <FixedLine stale={false} />}
      </section>
      {state.kind === "loading" && (
        <div role="status" className="scene-status">
          Loading the recorded evidence...
        </div>
      )}
      {state.kind === "error" && (
        <div role="alert">
          <Alert type="error" header={`Cannot show the recorded evidence: ${state.code}`}>
            {state.message}
          </Alert>
        </div>
      )}
      {doc && <NeedleSection doc={doc} />}
      {doc && <RecordedRun run={doc.recorded} />}
      {doc && <BoundsSection doc={doc} />}
      <LiveSection modelRequests={modelRequests} hybridCalls={doc?.hybrid.model_calls ?? null} />
      {doc && <AllResults doc={doc} />}
    </div>
  );
}
