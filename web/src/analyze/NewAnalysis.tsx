import { Button, SegmentedControl, Tiles } from "@cloudscape-design/components";
import { useEffect, useMemo, useState } from "react";
import type { AnalysisKind, AnalysisRequest, Limits, Mechanism, Strategy } from "../api/analyze";
import { formatNumber } from "../lib/formatNumber";
import { SectionHelp, Term } from "../guide/Guide";
import { DeterminismBadge } from "../guide/DeterminismBadge";

const ANALYSIS_LABELS: Record<AnalysisKind, string> = {
  verify: "Single pose",
  sweep: "Sweep",
  search: "Search",
};

const KIND_LABELS: Record<Mechanism["kind"], string> = {
  fixture: "Built-in",
  family: "Family",
  "step-sample": "STEP sample",
};

const DETERMINISM_FOR: Record<AnalysisKind, string> = {
  verify: "pose-measurement",
  sweep: "sweep",
  search: "search-seeded",
};

export interface NewAnalysisProps {
  mechanisms: readonly Mechanism[];
  limits: Limits;
  busy: boolean;
  /** The refusal of the last start, shown beside the Start button. */
  refusal: { code: string; message: string } | null;
  onStart: (request: AnalysisRequest) => void;
  onMechanismChange?: (mechanism: Mechanism) => void;
}

function midpoint([low, high]: [number, number]): number {
  return low + (high - low) / 2;
}

function wholeNumber(text: string): number | null {
  return /^[0-9]+$/.test(text.trim()) ? Number(text.trim()) : null;
}

function plainNumber(text: string): number | null {
  const value = text.trim();
  return /^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(value) ? Number(value) : null;
}

function DeclaredBox({ mechanism }: { mechanism: Mechanism }) {
  const { joint, deviation, requirement } = mechanism;
  return (
    <section className="panel declared" aria-labelledby="declared-title" data-section="declared">
      <h3 id="declared-title">Declared by {mechanism.title}</h3>
      <SectionHelp id="analyze.declared" />
      <dl className="facts">
        <dt>
          <Term name="requirement">Requirement</Term>
        </dt>
        <dd>{requirement.text}</dd>
        <dt>Checked pair</dt>
        <dd>{mechanism.checked_pair.join(" / ")}</dd>
        <dt>Joint</dt>
        <dd>
          {joint.id} ({joint.kind}), {formatNumber(joint.range[0])} to {formatNumber(joint.range[1])}{" "}
          {joint.unit}
        </dd>
        <dt>Deviation</dt>
        <dd>
          {deviation.id}, {formatNumber(deviation.range_mm[0])} to{" "}
          {formatNumber(deviation.range_mm[1])} mm
        </dd>
        <dt>Units</dt>
        <dd>
          length {mechanism.length_unit}, joint {joint.unit}
        </dd>
        {mechanism.step_files && (
          <>
            <dt>STEP files</dt>
            <dd>{mechanism.step_files.join(", ")}</dd>
          </>
        )}
      </dl>
      {mechanism.parameters && (
        <details className="param-box">
          <summary>Parameter box (read-only, {mechanism.parameters.length} parameters)</summary>
          <table>
            <caption className="visually-hidden">Planted parameters and their bounds</caption>
            <thead>
              <tr>
                <th scope="col">Parameter</th>
                <th scope="col">Value</th>
                <th scope="col">Bounds</th>
              </tr>
            </thead>
            <tbody>
              {mechanism.parameters.map((parameter) => (
                <tr key={parameter.name}>
                  <th scope="row">{parameter.name}</th>
                  <td>
                    {formatNumber(parameter.value)} {parameter.unit}
                  </td>
                  <td>
                    {formatNumber(parameter.low)} to {formatNumber(parameter.high)} {parameter.unit}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </section>
  );
}

/** The first screen of the workbench: choose a mechanism, choose an analysis, press Start. */
export function NewAnalysis({
  mechanisms,
  limits,
  busy,
  refusal,
  onStart,
  onMechanismChange,
}: NewAnalysisProps) {
  const [mechanismId, setMechanismId] = useState(mechanisms[0]?.id ?? "");
  const mechanism = useMemo(
    () => mechanisms.find((entry) => entry.id === mechanismId) ?? mechanisms[0],
    [mechanisms, mechanismId],
  );
  const [analysis, setAnalysis] = useState<AnalysisKind>("verify");
  const [q, setQ] = useState("");
  const [delta, setDelta] = useState("");
  const [qCount, setQCount] = useState(String(limits.defaults.q_count));
  const [deltaCount, setDeltaCount] = useState(String(limits.defaults.delta_count));
  const [budget, setBudget] = useState(String(limits.defaults.budget));
  const [seed, setSeed] = useState(String(limits.defaults.seed));
  const [strategy, setStrategy] = useState<Strategy>(limits.defaults.strategy);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    if (!mechanism) return;
    setQ(formatNumber(midpoint(mechanism.joint.range)));
    setDelta(formatNumber(midpoint(mechanism.deviation.range_mm)));
    if (!mechanism.analyses.includes(analysis)) setAnalysis(mechanism.analyses[0]);
    setProblem(null);
    onMechanismChange?.(mechanism);
    // The pose inputs restart from the new mechanism's declared ranges.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mechanism?.id]);

  // A message about a field goes when the reader edits any field or picks another analysis.
  useEffect(() => {
    setProblem(null);
  }, [analysis, q, delta, qCount, deltaCount, budget, seed, strategy]);

  if (!mechanism) return null;
  const unit = mechanism.joint.unit;
  const qLimit = limits.q_count;
  const dLimit = limits.delta_count;
  const planned = (wholeNumber(qCount) ?? 0) * (wholeNumber(deltaCount) ?? 0);

  const submit = () => {
    setProblem(null);
    if (analysis === "verify") {
      const qValue = plainNumber(q);
      const dValue = plainNumber(delta);
      const [qLow, qHigh] = mechanism.joint.range;
      const [dLow, dHigh] = mechanism.deviation.range_mm;
      if (qValue === null || qValue < qLow || qValue > qHigh) {
        return setProblem(
          `The joint value must be a number from ${formatNumber(qLow)} to ${formatNumber(qHigh)} ${unit}.`,
        );
      }
      if (dValue === null || dValue < dLow || dValue > dHigh) {
        return setProblem(
          `The deviation must be a number from ${formatNumber(dLow)} to ${formatNumber(dHigh)} mm.`,
        );
      }
      return onStart({ mechanism: mechanism.id, analysis, q: qValue, delta_mm: dValue });
    }
    if (analysis === "sweep") {
      const qc = wholeNumber(qCount);
      const dc = wholeNumber(deltaCount);
      if (qc === null || qc < qLimit[0] || qc > qLimit[1]) {
        return setProblem(`Joint values must be a whole number from ${qLimit[0]} to ${qLimit[1]}.`);
      }
      if (dc === null || dc < dLimit[0] || dc > dLimit[1]) {
        return setProblem(`Deviations must be a whole number from ${dLimit[0]} to ${dLimit[1]}.`);
      }
      if (qc * dc > limits.max_grid_points) {
        return setProblem(`The grid may hold at most ${limits.max_grid_points} poses.`);
      }
      return onStart({ mechanism: mechanism.id, analysis, q_count: qc, delta_count: dc });
    }
    const budgetValue = wholeNumber(budget);
    const seedValue = wholeNumber(seed);
    if (budgetValue === null || budgetValue < limits.budget[0] || budgetValue > limits.budget[1]) {
      return setProblem(`Budget must be a whole number from ${limits.budget[0]} to ${limits.budget[1]}.`);
    }
    if (seedValue === null || seedValue < limits.seed[0] || seedValue > limits.seed[1]) {
      return setProblem(`Seed must be a whole number from ${limits.seed[0]} to ${limits.seed[1]}.`);
    }
    return onStart({
      mechanism: mechanism.id,
      analysis,
      budget: budgetValue,
      seed: seedValue,
      strategy,
    });
  };

  return (
    <section className="panel new-analysis" aria-labelledby="new-analysis-title" data-section="new-analysis">
      <h2 id="new-analysis-title">New analysis</h2>
      <SectionHelp id="analyze.choose" />
      <Tiles
        ariaLabel="Mechanism"
        value={mechanism.id}
        onChange={({ detail }) => setMechanismId(detail.value)}
        columns={3}
        items={mechanisms.map((entry) => ({
          value: entry.id,
          label: entry.title,
          description: `${KIND_LABELS[entry.kind]}: ${entry.checked_pair.join(" / ")}`,
        }))}
      />
      <DeclaredBox mechanism={mechanism} />

      <h3 className="analysis-title">Analysis</h3>
      <SectionHelp id="analyze.analysis" />
      <SegmentedControl
        label="Analysis"
        selectedId={analysis}
        onChange={({ detail }) => setAnalysis(detail.selectedId as AnalysisKind)}
        options={mechanism.analyses.map((id) => ({ id, text: ANALYSIS_LABELS[id] }))}
      />
      <p className="analysis-determinism">
        <DeterminismBadge id={DETERMINISM_FOR[analysis]} />
      </p>

      <form
        className="analysis-form"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
        noValidate
      >
        {analysis === "verify" && (
          <>
            <label>
              <span>
                Joint value ({unit}) <small>{formatNumber(mechanism.joint.range[0])} to {formatNumber(mechanism.joint.range[1])}</small>
              </span>
              <input
                inputMode="decimal"
                value={q}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setQ(event.target.value)}
              />
            </label>
            <label>
              <span>
                Deviation (mm) <small>{formatNumber(mechanism.deviation.range_mm[0])} to {formatNumber(mechanism.deviation.range_mm[1])}</small>
              </span>
              <input
                inputMode="decimal"
                value={delta}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setDelta(event.target.value)}
              />
            </label>
          </>
        )}
        {analysis === "sweep" && (
          <>
            <label>
              <span>
                Joint values <small>{qLimit[0]} to {qLimit[1]}</small>
              </span>
              <input
                inputMode="numeric"
                value={qCount}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setQCount(event.target.value)}
              />
            </label>
            <label>
              <span>
                Deviations <small>{dLimit[0]} to {dLimit[1]}</small>
              </span>
              <input
                inputMode="numeric"
                value={deltaCount}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setDeltaCount(event.target.value)}
              />
            </label>
            <p className="form-note" role="status">
              {planned} poses planned, spread evenly over the declared ranges.
            </p>
          </>
        )}
        {analysis === "search" && (
          <>
            <label>
              <span>
                Budget <small>{limits.budget[0]} to {limits.budget[1]}</small>
              </span>
              <input
                inputMode="numeric"
                value={budget}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setBudget(event.target.value)}
              />
            </label>
            <label>
              <span>Seed</span>
              <input
                inputMode="numeric"
                value={seed}
                aria-invalid={problem !== null}
                aria-describedby={problem !== null ? "form-problem" : undefined}
                onChange={(event) => setSeed(event.target.value)}
              />
            </label>
            <label>
              <span>Strategy</span>
              <select value={strategy} onChange={(event) => setStrategy(event.target.value as Strategy)}>
                {limits.strategies.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <p className="form-note">
              A search spends up to its <Term name="budget">budget</Term> in credits, so it measures at most that many
              poses. The first poses are fixed, and later poses come from the <Term name="seed">seed</Term> or from the
              gaps already measured. Each pose is a real kernel measurement, so a large budget takes a while.
            </p>
          </>
        )}
        <div className="form-actions">
          <Button variant="primary" formAction="submit" disabled={busy}>
            {busy ? "Running..." : "Start"}
          </Button>
        </div>
      </form>
      {(problem || refusal) && (
        <div role="alert" id="form-problem" className="form-problem" data-problem>
          {problem ?? `${refusal?.code}: ${refusal?.message}`}
        </div>
      )}
    </section>
  );
}
