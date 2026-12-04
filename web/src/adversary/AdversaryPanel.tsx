import { Alert, Button, ExpandableSection } from "@cloudscape-design/components";
import { useEffect, useMemo, useState } from "react";
import {
  getAdversary,
  relationWords,
  type Adversary,
  type Baseline,
  type Claim,
  type Counted,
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
            <th scope="col">Analyst interval against this row</th>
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

function NeedleSection({ doc }: { doc: Adversary }) {
  const { needle } = doc;
  const rows = useMemo(
    () => comparisonRows(needle.hits, needle.boxes_with_a_hit, doc.needle_baselines, claimFor(doc, "needle")),
    [doc, needle],
  );
  const best = needle.best_no_model_baseline;
  return (
    <section className="panel needle" aria-labelledby="needle-title" data-section="needle">
      <h2 id="needle-title">
        The <Term name="needle">needle</Term> case
      </h2>
      <SectionHelp id="adversary.needle" />
      <p className="needle-headline">
        On {needle.boxes.count} needle boxes the {needle.role} analyst ({needle.model}, effort {needle.effort}) found a
        violated pose in {countText(needle.hits)} scored runs (95 percent Wilson interval {intervalText(needle.hits.wilson95)} %).{" "}
        {countText(needle.boxes_with_a_hit)} boxes had at least one hit. The best no-model baseline, {best.name}, hit{" "}
        {countText(best)} boxes (interval {intervalText(best.wilson95)} %).
      </p>
      <p className="panel-note">
        On the near-miss boxes the analyst raised {countText(needle.false_alarms)} false alarms in scored runs (interval{" "}
        {intervalText(needle.false_alarms.wilson95)} %).
      </p>
      <IntervalChart title={`Needle boxes, rung ${needle.rung}, arm ${needle.arm}`} rows={chartRows(rows)} />
      <ComparisonTable caption={`Needle boxes, rung ${needle.rung}: hit counts and intervals`} rows={rows} />
      <p className="panel-note">
        Compare rows only within one group of the chart. The analyst has several runs per box, and a baseline counts boxes
        or attempts.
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
        <dt>Budget</dt>
        <dd>{gateway.budget.map((entry) => `${entry.name.replace(/_/g, " ")} ${entry.limit}`).join(", ")}</dd>
        <dt>Answer fields</dt>
        <dd>
          The tool schema has {gateway.verdict_field_in_tool_schema ? "a verdict field" : "no verdict field"} and{" "}
          {gateway.gap_field_in_tool_schema ? "a gap field" : "no gap field"}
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

function LiveSection({ modelRequests }: { modelRequests: number | null }) {
  return (
    <section className="panel live" aria-labelledby="live-title" data-section="live">
      <h2 id="live-title">Live run</h2>
      <SectionHelp id="adversary.live" />
      <div className="recorded-actions">
        <Button disabled>Start a live run</Button>
      </div>
      <p>
        A live run calls a hosted model with your own key and spends quota
        {modelRequests === null ? "" : `, at most ${modelRequests} model requests`}. The browser never takes a key, so start
        it from a terminal:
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
          boxes. The best no-model baseline, {needle.ordinary.best_no_model_baseline.name}, hit{" "}
          {countText(needle.ordinary.best_no_model_baseline)} boxes.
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
                <th scope="col">Boxes</th>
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
            {doc.counts.records} records in {doc.record_files.length} files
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
          <summary>Record files and their digests</summary>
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
        <p className="fixed-line" data-fixed-line>
          {FIXED_LINE}
        </p>
        {doc?.ordinary_above_best_baseline && (
          <p className="fixed-line-warning" role="status">
            {FIXED_LINE_WARNING}
          </p>
        )}
        <p className="verdict-det">
          <DeterminismBadge id="analyst-proposals" />
        </p>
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
      {doc && <BoundsSection doc={doc} />}
      {doc && <RecordedRun run={doc.recorded} />}
      <LiveSection modelRequests={modelRequests} />
      {doc && <AllResults doc={doc} />}
    </div>
  );
}
