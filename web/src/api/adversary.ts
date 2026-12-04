import { ApiError, isRecord, numberField, request, stringField } from "./client";

/** A count with its rate and its 95 percent Wilson interval, as the API states it. */
export interface Counted {
  k: number;
  n: number;
  rate: number;
  wilson95: [number, number];
  level: string;
  unit: string;
}

export interface Baseline extends Counted {
  name: string;
  group: string;
  reads_own_results: boolean;
}

export interface Comparison {
  baseline: string;
  group: string;
  level: string;
  k: number;
  n: number;
  rate: number;
  wilson95: [number, number];
  relation: string;
}

export interface Claim {
  id: string;
  kind: string;
  rung: string;
  arm: string;
  stratum: string;
  holds: boolean;
  analyst: Counted;
  against: Comparison[];
}

export interface Quote {
  topic: string;
  file: string;
  heading: string;
  text: string;
}

/** Which step measured the first violated pose of each hit run. */
export interface PhaseSplit {
  model: number;
  optimiser: number;
  unattributed: number;
}

export interface RunsPerBox {
  rung: string;
  arm: string;
  by_stratum: Record<string, number>;
}

export interface Stratum {
  records: number;
  scored: number;
  label: string;
  hits: Counted | null;
  boxes_with_a_hit: Counted | null;
  false_alarms: Counted | null;
}

export interface Arm {
  id: string;
  role: string;
  effort: string;
  ablation: string | null;
  records: number;
  strata: { name: string; stratum: Stratum }[];
}

export interface Rung {
  id: string;
  report: string;
  records: number;
  arms: Arm[];
}

export interface RecordedPose {
  seq: number;
  call: number;
  angle_deg: number;
  offset_mm: number;
  verdict: string;
  gap_mm: number | null;
  cache_hit: boolean;
}

export interface RecordedCall {
  call: number;
  proposed_by: string;
  tool: string;
  model_text: string;
}

export interface RecordedRun {
  source: string;
  label: string;
  model_id: string;
  reasoning_effort: string;
  started_at: string;
  status: string;
  outcome: string;
  outcome_scope: string;
  distinct_poses_measured: number;
  summary: string;
  calls: RecordedCall[];
  poses: RecordedPose[];
  /** The angle and offset bounds the run searched, read from its record. */
  box: { angle_deg: [number, number]; offset_mm: [number, number] };
  /** The minimum clearance the gaps are read against, read from the verifier source. */
  requirement_mm: number;
  counters: { requested_evaluations: number; cache_hits: number; native_cad_calls: number };
  budget: { name: string; used: number; limit: number }[];
  comparison: {
    grid_evaluations: number;
    grid_smallest_gap_mm: number | null;
    run_smallest_gap_mm: number | null;
    note: string;
  };
}

export interface NeedleBlock {
  rung: string;
  arm: string;
  role: string;
  model: string;
  effort: string;
  boxes: { count: number; set: string };
  hits: Counted;
  boxes_with_a_hit: Counted;
  /** The best of the registered baselines. The sequential optimiser is not one of them. */
  best_registered_baseline: Baseline;
  sequential: Baseline;
  first_violated: PhaseSplit | null;
  false_alarms: Counted;
  near_miss_best: Baseline;
  ordinary: {
    hits: Counted;
    boxes_with_a_hit: Counted;
    best_registered_baseline: Baseline;
    sequential: Baseline;
    first_violated: PhaseSplit | null;
  };
  not_scored: Record<string, number>;
}

export interface Gateway {
  tools: { name: string; max_items_per_call: number }[];
  max_poses_per_call: number;
  budget: { name: string; limit: number }[];
  verdict_field_in_tool_schema: boolean;
  gap_field_in_tool_schema: boolean;
  poses_are_cached: boolean;
  cache_hit_spends_a_credit: boolean;
  temperature: number;
}

export interface Hybrid {
  design: string;
  poses_per_run: number;
  model_calls: number;
  model_poses_max: number;
  optimiser: string;
  /** Where the search starts, as the code states it. */
  optimiser_start: string;
  /** How many recorded hybrid runs carry a summary written by the model. */
  model_written_summaries: number;
}

export interface Adversary {
  needle: NeedleBlock;
  needle_baselines: Baseline[];
  ordinary_baselines: Baseline[];
  claims: Claim[];
  rungs: Rung[];
  quotes: Quote[];
  counts: {
    models: number;
    fixtures: number;
    oracles: number;
    needle_boxes: number;
    records: number;
    runs_per_box: RunsPerBox;
  };
  interval_rounding: string;
  ordinary_above_best_baseline: boolean;
  needle_above_best_baseline: boolean;
  gateway: Gateway;
  hybrid: Hybrid;
  recorded: RecordedRun;
  record_files: { path: string; sha256: string; kind: string }[];
}

function bad(message: string): never {
  throw new ApiError(0, "invalid_response", message);
}

function rec(value: unknown, label: string): Record<string, unknown> {
  return isRecord(value) ? value : bad(`${label} is not an object`);
}

function list(value: unknown, label: string): unknown[] {
  return Array.isArray(value) ? value : bad(`${label} is not a list`);
}

function interval(value: unknown, label: string): [number, number] {
  if (!Array.isArray(value) || value.length !== 2 || !value.every((v) => typeof v === "number")) {
    return bad(`${label} is not an interval`);
  }
  return [value[0] as number, value[1] as number];
}

function counted(value: unknown, label: string): Counted {
  const record = rec(value, label);
  return {
    k: numberField(record, "k"),
    n: numberField(record, "n"),
    rate: numberField(record, "rate"),
    wilson95: interval(record.wilson95, `${label} interval`),
    level: stringField(record, "level"),
    unit: stringField(record, "unit"),
  };
}

function baseline(value: unknown, label: string): Baseline {
  const record = rec(value, label);
  return {
    ...counted(record, label),
    name: stringField(record, "name"),
    group: stringField(record, "group"),
    reads_own_results: record.reads_own_results === true,
  };
}

function comparison(value: unknown): Comparison {
  const record = rec(value, "a comparison");
  return {
    baseline: stringField(record, "baseline"),
    group: stringField(record, "group"),
    level: stringField(record, "level"),
    k: numberField(record, "k"),
    n: numberField(record, "n"),
    rate: numberField(record, "rate"),
    wilson95: interval(record.wilson95, "comparison interval"),
    relation: stringField(record, "relation"),
  };
}

function claim(value: unknown): Claim {
  const record = rec(value, "a claim");
  return {
    id: stringField(record, "id"),
    kind: stringField(record, "kind"),
    rung: stringField(record, "rung"),
    arm: stringField(record, "arm"),
    stratum: stringField(record, "stratum"),
    holds: record.holds === true,
    analyst: counted(record.analyst, "claim analyst"),
    against: list(record.against, "claim against").flatMap((entry) =>
      isRecord(entry) && "relation" in entry ? [comparison(entry)] : [],
    ),
  };
}

function optionalCounted(value: unknown, label: string): Counted | null {
  return isRecord(value) ? counted(value, label) : null;
}

function stratum(value: unknown): Stratum {
  const record = rec(value, "a stratum");
  return {
    records: numberField(record, "records"),
    scored: numberField(record, "scored"),
    label: stringField(record, "label"),
    hits: optionalCounted(record.hits, "hits"),
    boxes_with_a_hit: optionalCounted(record.boxes_with_a_hit, "boxes with a hit"),
    false_alarms: optionalCounted(record.false_alarms, "false alarms"),
  };
}

function rung(value: unknown): Rung {
  const record = rec(value, "a rung");
  return {
    id: stringField(record, "id"),
    report: stringField(record, "report"),
    records: numberField(record, "records"),
    arms: list(record.arms, "arms").map((raw) => {
      const arm = rec(raw, "an arm");
      return {
        id: stringField(arm, "id"),
        role: stringField(arm, "role"),
        effort: stringField(arm, "effort"),
        ablation: typeof arm.ablation === "string" ? arm.ablation : null,
        records: numberField(arm, "records"),
        strata: Object.entries(rec(arm.strata, "strata")).map(([name, entry]) => ({
          name,
          stratum: stratum(entry),
        })),
      };
    }),
  };
}

function recorded(value: unknown): RecordedRun {
  const record = rec(value, "the recorded run");
  const box = rec(record.box, "the recorded box");
  const analysis = rec(record.analysis, "the recorded analysis");
  const counters = rec(record.counters, "the recorded counters");
  const budget = rec(record.budget, "the recorded budget");
  const comparison = rec(record.comparison, "the recorded comparison");
  return {
    source: stringField(record, "source"),
    label: stringField(record, "label"),
    model_id: stringField(record, "model_id"),
    reasoning_effort: stringField(record, "reasoning_effort"),
    started_at: stringField(record, "started_at"),
    status: stringField(record, "status"),
    outcome: stringField(record, "outcome"),
    outcome_scope: stringField(record, "outcome_scope"),
    distinct_poses_measured: numberField(record, "distinct_poses_measured"),
    summary: stringField(analysis, "summary"),
    calls: list(record.calls, "recorded calls").map((raw) => {
      const call = rec(raw, "a recorded call");
      return {
        call: numberField(call, "call"),
        proposed_by: stringField(call, "proposed_by"),
        tool: stringField(call, "tool"),
        model_text: typeof call.model_text === "string" ? call.model_text : "",
      };
    }),
    poses: list(record.poses, "recorded poses").map((raw) => {
      const pose = rec(raw, "a recorded pose");
      return {
        seq: numberField(pose, "seq"),
        call: numberField(pose, "call"),
        angle_deg: numberField(pose, "angle_deg"),
        offset_mm: numberField(pose, "offset_mm"),
        verdict: stringField(pose, "verdict"),
        gap_mm: typeof pose.gap_mm === "number" ? pose.gap_mm : null,
        cache_hit: pose.cache_hit === true,
      };
    }),
    box: { angle_deg: interval(box.angle_deg, "the recorded angle bounds"), offset_mm: interval(box.offset_mm, "the recorded offset bounds") },
    requirement_mm: numberField(record, "requirement_mm"),
    counters: {
      requested_evaluations: numberField(counters, "requested_evaluations"),
      cache_hits: numberField(counters, "cache_hits"),
      native_cad_calls: numberField(counters, "native_cad_calls"),
    },
    budget: Object.entries(budget).flatMap(([name, entry]) =>
      isRecord(entry) && typeof entry.used === "number" && typeof entry.limit === "number"
        ? [{ name, used: entry.used, limit: entry.limit }]
        : [],
    ),
    comparison: {
      grid_evaluations: numberField(comparison, "grid_evaluations"),
      grid_smallest_gap_mm: typeof comparison.grid_smallest_gap_mm === "number" ? comparison.grid_smallest_gap_mm : null,
      run_smallest_gap_mm: typeof comparison.run_smallest_gap_mm === "number" ? comparison.run_smallest_gap_mm : null,
      note: stringField(comparison, "note"),
    },
  };
}

function gateway(value: unknown): Gateway {
  const record = rec(value, "the gateway");
  const limits = rec(rec(record.budget, "the gateway budget").limits, "the budget limits");
  const cache = rec(record.cache, "the gateway cache");
  const sampling = rec(record.sampling, "the gateway sampling");
  const maxPoses = rec(record.max_poses_per_call, "the pose cap");
  return {
    tools: list(record.tools, "tools").map((raw) => {
      const tool = rec(raw, "a tool");
      return { name: stringField(tool, "name"), max_items_per_call: numberField(tool, "max_items_per_call") };
    }),
    max_poses_per_call: numberField(maxPoses, "value"),
    budget: Object.entries(limits).flatMap(([name, limit]) =>
      typeof limit === "number" ? [{ name, limit }] : [],
    ),
    verdict_field_in_tool_schema: record.verdict_field_in_tool_schema === true,
    gap_field_in_tool_schema: record.gap_field_in_tool_schema === true,
    poses_are_cached: cache.poses_are_cached === true,
    cache_hit_spends_a_credit: cache.cache_hit_spends_a_credit === true,
    temperature: numberField(sampling, "temperature"),
  };
}

function hybrid(value: unknown): Hybrid {
  const record = rec(value, "the hybrid");
  const optimiser = rec(record.optimiser, "the optimiser");
  return {
    design: stringField(record, "design"),
    poses_per_run: numberField(record, "poses_per_run"),
    model_calls: numberField(record, "model_calls"),
    model_poses_max: numberField(record, "model_poses_max"),
    optimiser: stringField(optimiser, "method"),
    optimiser_start: stringField(optimiser, "start"),
    model_written_summaries: numberField(record, "model_written_summaries"),
  };
}

function phaseSplit(value: unknown): PhaseSplit | null {
  if (!isRecord(value)) return null;
  return {
    model: numberField(value, "model"),
    optimiser: numberField(value, "optimiser"),
    unattributed: numberField(value, "unattributed"),
  };
}

function runsPerBox(value: unknown): RunsPerBox {
  const record = rec(value, "the runs per box");
  const strata = rec(record.by_stratum, "the runs per box by stratum");
  return {
    rung: stringField(record, "rung"),
    arm: stringField(record, "arm"),
    by_stratum: Object.fromEntries(
      Object.entries(strata).flatMap(([name, count]) => (typeof count === "number" ? [[name, count]] : [])),
    ),
  };
}

export function parseAdversary(body: unknown): Adversary {
  const root = rec(body, "the adversary document");
  const needle = rec(root.needle, "the needle block");
  const nearMiss = rec(needle.near_miss, "the near-miss block");
  const ordinary = rec(needle.ordinary, "the ordinary block");
  const limits = rec(root.limits, "the limits");
  const counts = rec(limits.counts, "the limit counts");
  const computed = rec(limits.computed, "the computed limits");
  const baselines = rec(root.baselines, "the baselines");
  const n1 = rec(baselines.n1, "the needle baselines");
  const e1 = rec(baselines.e1, "the ordinary baselines");
  return {
    needle: {
      rung: stringField(needle, "rung"),
      arm: stringField(needle, "arm"),
      role: stringField(needle, "role"),
      model: stringField(needle, "model"),
      effort: stringField(needle, "effort"),
      boxes: {
        count: numberField(rec(needle.boxes, "the needle boxes"), "count"),
        set: stringField(rec(needle.boxes, "the needle boxes"), "set"),
      },
      hits: counted(needle.hits, "needle hits"),
      boxes_with_a_hit: counted(needle.boxes_with_a_hit, "needle boxes with a hit"),
      best_registered_baseline: baseline(needle.best_registered_baseline, "the best registered baseline"),
      sequential: baseline(needle.sequential_bayesian_optimizer, "the sequential optimiser"),
      first_violated: phaseSplit(needle.first_violated_pose_phase),
      false_alarms: counted(nearMiss.false_alarms, "false alarms"),
      near_miss_best: baseline(nearMiss.best_registered_baseline, "the near-miss baseline"),
      ordinary: {
        hits: counted(ordinary.hits, "ordinary hits"),
        boxes_with_a_hit: counted(ordinary.boxes_with_a_hit, "ordinary boxes with a hit"),
        best_registered_baseline: baseline(ordinary.best_registered_baseline, "the best ordinary baseline"),
        sequential: baseline(ordinary.sequential_bayesian_optimizer, "the ordinary sequential optimiser"),
        first_violated: phaseSplit(ordinary.first_violated_pose_phase),
      },
      not_scored: Object.fromEntries(
        Object.entries(rec(needle.not_scored, "the not-scored counts")).flatMap(([name, value]) =>
          typeof value === "number" ? [[name, value]] : [],
        ),
      ),
    },
    needle_baselines: list(n1.needle, "needle baselines").map((entry) => baseline(entry, "a baseline")),
    ordinary_baselines: list(e1.ordinary, "ordinary baselines").map((entry) => baseline(entry, "a baseline")),
    claims: list(root.verdict_summary, "the claims").map(claim),
    rungs: list(root.rungs, "the rungs").map(rung),
    quotes: list(limits.quotes, "the limit quotes").map((raw) => {
      const quote = rec(raw, "a limit quote");
      return {
        topic: stringField(quote, "topic"),
        file: stringField(quote, "file"),
        heading: stringField(quote, "heading"),
        text: stringField(quote, "text"),
      };
    }),
    counts: {
      models: numberField(rec(counts.models, "the model count"), "count"),
      fixtures: numberField(rec(counts.fixtures, "the fixture count"), "count"),
      oracles: numberField(rec(counts.oracles, "the oracle count"), "count"),
      needle_boxes: numberField(counts, "needle_boxes"),
      records: numberField(counts, "records"),
      runs_per_box: runsPerBox(counts.runs_per_box),
    },
    interval_rounding: stringField(rec(root.interval_method, "the interval method"), "rounding"),
    needle_above_best_baseline: computed.needle_boxes_analyst_interval_above_best_baseline === true,
    ordinary_above_best_baseline: computed.ordinary_boxes_analyst_interval_above_best_baseline === true,
    gateway: gateway(root.gateway),
    hybrid: hybrid(root.hybrid),
    recorded: recorded(root.recorded_run),
    record_files: list(root.records, "the records").map((raw) => {
      const file = rec(raw, "a record file");
      return { path: stringField(file, "path"), sha256: stringField(file, "sha256"), kind: stringField(file, "kind") };
    }),
  };
}

export async function getAdversary(): Promise<Adversary> {
  return parseAdversary(await request("api/v1/adversary"));
}

/** Words for the relation the API states between the analyst interval and a baseline. */
export function relationWords(relation: string): string {
  if (relation === "above") return "analyst above";
  if (relation === "below") return "analyst below";
  if (relation === "overlaps") return "intervals overlap";
  return relation;
}
