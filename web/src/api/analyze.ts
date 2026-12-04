import {
  ApiError,
  isRecord,
  nullableNumber,
  numberField,
  request,
  stringArray,
  stringField,
  type RunProgress,
} from "./client";

export type MechanismKind = "fixture" | "family" | "step-sample";
export type AnalysisKind = "verify" | "sweep" | "search";
export type Strategy = "seeded" | "sobol" | "differential-evolution";

export interface MechanismParameter {
  name: string;
  value: number;
  unit: string;
  low: number;
  high: number;
  description: string;
}

export interface Mechanism {
  id: string;
  kind: MechanismKind;
  title: string;
  summary: string;
  checked_pair: [string, string];
  requirement: { id: string; type: string; parts: string[]; minimum_mm: number; text: string };
  joint: { id: string; kind: string; unit: "deg" | "mm"; range: [number, number] };
  deviation: { id: string; range_mm: [number, number] };
  length_unit: string;
  analyses: AnalysisKind[];
  parameters: MechanismParameter[] | null;
  step_files: string[] | null;
  sidecar_file: string | null;
}

export interface Limits {
  q_count: [number, number];
  delta_count: [number, number];
  max_grid_points: number;
  budget: [number, number];
  seed: [number, number];
  strategies: Strategy[];
  defaults: {
    budget: number;
    seed: number;
    strategy: Strategy;
    q_count: number;
    delta_count: number;
  };
}

export interface Catalog {
  mechanisms: Mechanism[];
  limits: Limits;
}

function invalid(message: string): never {
  throw new ApiError(0, "invalid_response", message);
}

function pair(value: unknown, label: string): [number, number] {
  if (
    !Array.isArray(value) ||
    value.length !== 2 ||
    !value.every((entry) => typeof entry === "number" && Number.isFinite(entry))
  ) {
    return invalid(`${label} is not two finite numbers`);
  }
  return [value[0] as number, value[1] as number];
}

function parseParameter(value: unknown): MechanismParameter {
  if (!isRecord(value)) return invalid("a parameter is not an object");
  return {
    name: stringField(value, "name"),
    value: numberField(value, "value"),
    unit: stringField(value, "unit"),
    low: numberField(value, "low"),
    high: numberField(value, "high"),
    description: stringField(value, "description"),
  };
}

function parseMechanism(value: unknown): Mechanism {
  if (!isRecord(value)) return invalid("a mechanism is not an object");
  const requirement = value.requirement;
  const joint = value.joint;
  const deviation = value.deviation;
  if (!isRecord(requirement) || !isRecord(joint) || !isRecord(deviation)) {
    return invalid("a mechanism lacks its requirement, joint or deviation");
  }
  const checkedPair = stringArray(value.checked_pair, "checked_pair");
  if (checkedPair.length !== 2) return invalid("checked_pair does not hold two parts");
  const unit = joint.unit === "mm" ? "mm" : joint.unit === "deg" ? "deg" : invalid("joint unit");
  return {
    id: stringField(value, "id"),
    kind: stringField(value, "kind") as MechanismKind,
    title: stringField(value, "title"),
    summary: stringField(value, "summary"),
    checked_pair: [checkedPair[0], checkedPair[1]],
    requirement: {
      id: stringField(requirement, "id"),
      type: stringField(requirement, "type"),
      parts: stringArray(requirement.parts, "requirement parts"),
      minimum_mm: numberField(requirement, "minimum_mm"),
      text: stringField(requirement, "text"),
    },
    joint: {
      id: stringField(joint, "id"),
      kind: stringField(joint, "kind"),
      unit,
      range: pair(joint.range, "joint range"),
    },
    deviation: {
      id: stringField(deviation, "id"),
      range_mm: pair(deviation.range_mm, "deviation range"),
    },
    length_unit: stringField(value, "length_unit"),
    analyses: stringArray(value.analyses, "analyses") as AnalysisKind[],
    parameters: Array.isArray(value.parameters) ? value.parameters.map(parseParameter) : null,
    step_files: Array.isArray(value.step_files) ? stringArray(value.step_files, "step_files") : null,
    sidecar_file: typeof value.sidecar_file === "string" ? value.sidecar_file : null,
  };
}

function parseLimits(value: unknown): Limits {
  if (!isRecord(value) || !isRecord(value.defaults)) return invalid("limits are missing");
  const defaults = value.defaults;
  return {
    q_count: pair(value.q_count, "q_count"),
    delta_count: pair(value.delta_count, "delta_count"),
    max_grid_points: numberField(value, "max_grid_points"),
    budget: pair(value.budget, "budget"),
    seed: pair(value.seed, "seed"),
    strategies: stringArray(value.strategies, "strategies") as Strategy[],
    defaults: {
      budget: numberField(defaults, "budget"),
      seed: numberField(defaults, "seed"),
      strategy: stringField(defaults, "strategy") as Strategy,
      q_count: numberField(defaults, "q_count"),
      delta_count: numberField(defaults, "delta_count"),
    },
  };
}

export async function getCatalog(): Promise<Catalog> {
  const body = await request("api/v1/mechanisms");
  if (!isRecord(body) || !Array.isArray(body.mechanisms)) return invalid("no mechanisms");
  return { mechanisms: body.mechanisms.map(parseMechanism), limits: parseLimits(body.limits) };
}

export type AnalysisRequest =
  | { mechanism: string; analysis: "verify"; q: number; delta_mm: number }
  | { mechanism: string; analysis: "sweep"; q_count: number; delta_count: number }
  | { mechanism: string; analysis: "search"; budget: number; seed: number; strategy: Strategy };

export async function createAssemblyRun(
  analysis: AnalysisRequest,
): Promise<{ run_id: string; status: string }> {
  const body = await request("api/v1/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "assembly", ...analysis }),
  });
  if (!isRecord(body)) return invalid("run is not an object");
  return { run_id: stringField(body, "run_id"), status: stringField(body, "status") };
}

export async function cancelRun(runId: string): Promise<void> {
  await request(`api/v1/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
}

export interface RunRow {
  run_id: string;
  kind: string;
  mechanism: string;
  analysis: string | null;
  status: string;
  verdict: string | null;
  conclusion: string | null;
  search_status: string | null;
  created_at: string | null;
  progress: RunProgress | null;
  error: { code: string; message: string } | null;
}

function parseRow(value: unknown): RunRow {
  if (!isRecord(value)) return invalid("a run row is not an object");
  const progress = value.progress;
  const error = value.error;
  return {
    run_id: stringField(value, "run_id"),
    kind: stringField(value, "kind"),
    mechanism: stringField(value, "mechanism"),
    analysis: typeof value.analysis === "string" ? value.analysis : null,
    status: stringField(value, "status"),
    verdict: typeof value.verdict === "string" ? value.verdict : null,
    conclusion: typeof value.conclusion === "string" ? value.conclusion : null,
    search_status: typeof value.search_status === "string" ? value.search_status : null,
    created_at: typeof value.created_at === "string" ? value.created_at : null,
    progress: isRecord(progress)
      ? {
          measured: numberField(progress, "measured"),
          planned: nullableNumber(progress, "planned"),
          budget: nullableNumber(progress, "budget"),
        }
      : null,
    error:
      isRecord(error) && typeof error.code === "string" && typeof error.message === "string"
        ? { code: error.code, message: error.message }
        : null,
  };
}

export async function listRuns(): Promise<RunRow[]> {
  const body = await request("api/v1/runs");
  if (!isRecord(body) || !Array.isArray(body.runs)) return invalid("no runs list");
  return body.runs.map(parseRow);
}
