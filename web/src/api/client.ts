import { assetUrl } from "../lib/assetUrl";
import { parseManifest, type Manifest } from "../manifest/parseManifest";

export interface FixtureInfo {
  name: string;
  checked_pair: string[];
  angle_bounds_deg: [number, number];
  offset_bounds_mm: [number, number];
  minimum_clearance_mm: number;
  oracle_tolerance_mm: number;
  ambiguity_band_mm: number;
  length_unit: string;
  angle_unit: string;
}

export interface RunStatus {
  run_id: string;
  kind: string;
  status: string;
  verdict: string | null;
  result_id: string | null;
  conclusion: string | null;
  scope: string | null;
  search_status: string | null;
  artifacts: string[];
  fixture: FixtureInfo;
  error: { code: string; message: string } | null;
  mesh_error: string | null;
}

export interface Finding {
  scenario: { angle_deg: number; offset_mm: number };
  verdict: string;
  distance_mm: number | null;
  threshold_mm: number;
  witness_points_mm: [number, number, number][] | null;
  reason_codes: string[];
  result_id: string | null;
}

export interface Findings {
  run_id: string;
  status: string;
  conclusion: string | null;
  scope: string | null;
  findings: Finding[];
}

export interface ReplayResult {
  replay: string;
  matched: boolean;
  result_id: string;
  stored_verdict: string;
  replayed_verdict: string;
  stored_distance_mm: number | null;
  replayed_distance_mm: number | null;
  distance_difference_mm: number | null;
  distance_tolerance_mm: number;
}

export interface VerificationResult {
  result_id: string;
  execution: string;
  scenario: { angle_deg: number; offset_mm: number };
  query: {
    minimum_distance_mm: number | null;
    witness_points_mm: [number, number, number][] | null;
    relation: string;
  };
  constraints: {
    verdict: string;
    measured_distance_mm: number | null;
    threshold_mm: number;
    reason_codes: string[];
  }[];
  scope: { checked_pair: string[]; statement: string };
}

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/** Resolve a relative API path against the document and keep it on this origin. */
export function apiUrl(relativePath: string): string {
  return assetUrl(relativePath);
}

export function artifactUrl(runId: string, name: string): string {
  return assetUrl(
    `api/v1/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(name)}`,
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new ApiError(response.status, "invalid_json", "the server did not return JSON");
  }
}

async function request(path: string, init?: RequestInit): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), init);
  } catch (error) {
    throw new ApiError(
      0,
      "network_error",
      error instanceof Error ? error.message : "the local API is unreachable",
    );
  }
  const body = await readJson(response);
  if (!response.ok) {
    const error = isRecord(body) && isRecord(body.error) ? body.error : {};
    const code = typeof error.code === "string" ? error.code : "request_failed";
    const message = typeof error.message === "string" ? error.message : `HTTP ${response.status}`;
    throw new ApiError(response.status, code, message);
  }
  return body;
}

function numberField(record: Record<string, unknown>, key: string): number {
  const value = record[key];
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new ApiError(0, "invalid_response", `${key} is not a finite number`);
  }
  return value;
}

function nullableNumber(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  if (value === null) return null;
  return numberField(record, key);
}

function stringField(record: Record<string, unknown>, key: string): string {
  const value = record[key];
  if (typeof value !== "string") {
    throw new ApiError(0, "invalid_response", `${key} is not a string`);
  }
  return value;
}

function stringArray(value: unknown, label: string): string[] {
  if (!Array.isArray(value) || !value.every((entry) => typeof entry === "string")) {
    throw new ApiError(0, "invalid_response", `${label} is not a string array`);
  }
  return value;
}

function parseFixture(value: unknown): FixtureInfo {
  if (!isRecord(value)) throw new ApiError(0, "invalid_response", "fixture is not an object");
  const angle = value.angle_bounds_deg;
  const offset = value.offset_bounds_mm;
  if (
    !Array.isArray(angle) ||
    angle.length !== 2 ||
    !angle.every((entry) => typeof entry === "number" && Number.isFinite(entry)) ||
    !Array.isArray(offset) ||
    offset.length !== 2 ||
    !offset.every((entry) => typeof entry === "number" && Number.isFinite(entry))
  ) {
    throw new ApiError(0, "invalid_response", "fixture bounds are not finite pairs");
  }
  return {
    name: stringField(value, "name"),
    checked_pair: stringArray(value.checked_pair, "checked_pair"),
    angle_bounds_deg: [angle[0] as number, angle[1] as number],
    offset_bounds_mm: [offset[0] as number, offset[1] as number],
    minimum_clearance_mm: numberField(value, "minimum_clearance_mm"),
    oracle_tolerance_mm: numberField(value, "oracle_tolerance_mm"),
    ambiguity_band_mm: numberField(value, "ambiguity_band_mm"),
    length_unit: stringField(value, "length_unit"),
    angle_unit: stringField(value, "angle_unit"),
  };
}

function parseRunStatus(value: unknown): RunStatus {
  if (!isRecord(value)) throw new ApiError(0, "invalid_response", "status is not an object");
  const error = value.error;
  return {
    run_id: stringField(value, "run_id"),
    kind: stringField(value, "kind"),
    status: stringField(value, "status"),
    verdict: typeof value.verdict === "string" ? value.verdict : null,
    result_id: typeof value.result_id === "string" ? value.result_id : null,
    conclusion: typeof value.conclusion === "string" ? value.conclusion : null,
    scope: typeof value.scope === "string" ? value.scope : null,
    search_status: typeof value.search_status === "string" ? value.search_status : null,
    artifacts: stringArray(value.artifacts, "artifacts"),
    fixture: parseFixture(value.fixture),
    error:
      isRecord(error) && typeof error.code === "string" && typeof error.message === "string"
        ? { code: error.code, message: error.message }
        : null,
    mesh_error: typeof value.mesh_error === "string" ? value.mesh_error : null,
  };
}

function parsePoint(value: unknown): [number, number, number] {
  if (
    !Array.isArray(value) ||
    value.length !== 3 ||
    !value.every((entry) => typeof entry === "number" && Number.isFinite(entry))
  ) {
    throw new ApiError(0, "invalid_response", "a witness point is not three finite numbers");
  }
  return [value[0] as number, value[1] as number, value[2] as number];
}

function parseFinding(value: unknown): Finding {
  if (!isRecord(value) || !isRecord(value.scenario)) {
    throw new ApiError(0, "invalid_response", "finding is not an object");
  }
  const points = value.witness_points_mm;
  return {
    scenario: {
      angle_deg: numberField(value.scenario, "angle_deg"),
      offset_mm: numberField(value.scenario, "offset_mm"),
    },
    verdict: stringField(value, "verdict"),
    distance_mm: nullableNumber(value, "distance_mm"),
    threshold_mm: numberField(value, "threshold_mm"),
    witness_points_mm:
      points === null ? null : Array.isArray(points) ? points.map(parsePoint) : null,
    reason_codes: stringArray(value.reason_codes, "reason_codes"),
    result_id: typeof value.result_id === "string" ? value.result_id : null,
  };
}

export async function createRun(
  angleDeg: number,
  offsetMm: number,
): Promise<{ run_id: string; status: string }> {
  const body = await request("api/v1/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: "verify", angle_deg: angleDeg, offset_mm: offsetMm }),
  });
  if (!isRecord(body)) throw new ApiError(0, "invalid_response", "run is not an object");
  return { run_id: stringField(body, "run_id"), status: stringField(body, "status") };
}

export async function getStatus(runId: string): Promise<RunStatus> {
  return parseRunStatus(
    await request(`api/v1/runs/${encodeURIComponent(runId)}/status`),
  );
}

export async function getFindings(runId: string): Promise<Findings> {
  const body = await request(`api/v1/runs/${encodeURIComponent(runId)}/findings`);
  if (!isRecord(body) || !Array.isArray(body.findings)) {
    throw new ApiError(0, "invalid_response", "findings is not an object");
  }
  return {
    run_id: stringField(body, "run_id"),
    status: stringField(body, "status"),
    conclusion: typeof body.conclusion === "string" ? body.conclusion : null,
    scope: typeof body.scope === "string" ? body.scope : null,
    findings: body.findings.map(parseFinding),
  };
}

export async function replayRun(runId: string): Promise<ReplayResult> {
  const body = await request(`api/v1/runs/${encodeURIComponent(runId)}/replay`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!isRecord(body)) throw new ApiError(0, "invalid_response", "replay is not an object");
  return {
    replay: stringField(body, "replay"),
    matched: body.matched === true,
    result_id: stringField(body, "result_id"),
    stored_verdict: stringField(body, "stored_verdict"),
    replayed_verdict: stringField(body, "replayed_verdict"),
    stored_distance_mm: nullableNumber(body, "stored_distance_mm"),
    replayed_distance_mm: nullableNumber(body, "replayed_distance_mm"),
    distance_difference_mm: nullableNumber(body, "distance_difference_mm"),
    distance_tolerance_mm: numberField(body, "distance_tolerance_mm"),
  };
}

export async function evaluatePose(
  angleDeg: number,
  offsetMm: number,
): Promise<VerificationResult> {
  const body = await request("api/v1/evaluate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ angle_deg: angleDeg, offset_mm: offsetMm }),
  });
  if (!isRecord(body) || !isRecord(body.result)) {
    throw new ApiError(0, "invalid_response", "evaluate has no result");
  }
  const result = body.result;
  const query = result.query;
  const constraints = result.constraints;
  if (!isRecord(query) || !Array.isArray(constraints) || !isRecord(result.scope)) {
    throw new ApiError(0, "invalid_response", "the result is missing query or constraints");
  }
  return {
    result_id: stringField(result, "result_id"),
    execution: stringField(result, "execution"),
    scenario: {
      angle_deg: numberField(result.scenario as Record<string, unknown>, "angle_deg"),
      offset_mm: numberField(result.scenario as Record<string, unknown>, "offset_mm"),
    },
    query: {
      minimum_distance_mm: nullableNumber(query, "minimum_distance_mm"),
      witness_points_mm:
        query.witness_points_mm === null
          ? null
          : Array.isArray(query.witness_points_mm)
            ? query.witness_points_mm.map(parsePoint)
            : null,
      relation: stringField(query, "relation"),
    },
    constraints: constraints.map((entry) => {
      if (!isRecord(entry)) {
        throw new ApiError(0, "invalid_response", "a constraint is not an object");
      }
      return {
        verdict: stringField(entry, "verdict"),
        measured_distance_mm: nullableNumber(entry, "measured_distance_mm"),
        threshold_mm: numberField(entry, "threshold_mm"),
        reason_codes: stringArray(entry.reason_codes, "reason_codes"),
      };
    }),
    scope: {
      checked_pair: stringArray(result.scope.checked_pair, "checked_pair"),
      statement: stringField(result.scope, "statement"),
    },
  };
}

export async function fetchRunManifest(runId: string): Promise<Manifest> {
  const response = await fetch(artifactUrl(runId, "mesh-manifest.json"));
  if (!response.ok) {
    throw new ApiError(response.status, "manifest_unavailable", `HTTP ${response.status}`);
  }
  let raw: unknown;
  try {
    raw = await response.json();
  } catch {
    throw new ApiError(response.status, "manifest_invalid_json", "the manifest is not JSON");
  }
  return parseManifest(raw);
}