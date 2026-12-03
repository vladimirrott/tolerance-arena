import type { VerificationResult } from "../api/client";

export interface Pose {
  angleDeg: number;
  offsetMm: number;
}

export interface ScrubSample {
  pose: Pose;
  gapMm: number | null;
  verdict: string | null;
  thresholdMm: number | null;
  resultId: string;
  scope: string;
  relation: string;
}

export interface ScrubError {
  code: string;
  message: string;
}

export interface ScrubState {
  target: Pose | null;
  inFlight: Pose | null;
  revision: number;
  inFlightRevision: number | null;
  last: ScrubSample | null;
  error: ScrubError | null;
}

export type ScrubAction =
  | { type: "request"; pose: Pose }
  | { type: "resolve"; revision: number; sample: ScrubSample }
  | { type: "reject"; revision: number; error: ScrubError };

export interface ScrubTransition {
  state: ScrubState;
  send: Pose | null;
}

export const INITIAL_SCRUB_STATE: ScrubState = {
  target: null,
  inFlight: null,
  revision: 0,
  inFlightRevision: null,
  last: null,
  error: null,
};

function followUp(state: ScrubState, completedRevision: number): ScrubTransition {
  if (state.target === null || state.revision === completedRevision) {
    return { state, send: null };
  }
  return {
    state: {
      ...state,
      inFlight: state.target,
      inFlightRevision: state.revision,
    },
    send: state.target,
  };
}

/** One query at a time. The latest requested pose is the only follow-up. */
export function reduceScrub(state: ScrubState, action: ScrubAction): ScrubTransition {
  if (action.type === "request") {
    const revision = state.revision + 1;
    if (state.inFlight !== null) {
      return {
        state: { ...state, target: action.pose, revision, error: null },
        send: null,
      };
    }
    return {
      state: {
        ...state,
        target: action.pose,
        revision,
        inFlight: action.pose,
        inFlightRevision: revision,
        error: null,
      },
      send: action.pose,
    };
  }
  if (action.revision !== state.inFlightRevision || state.inFlight === null) {
    return { state, send: null };
  }
  if (action.type === "resolve") {
    return followUp(
      {
        ...state,
        inFlight: null,
        inFlightRevision: null,
        last: action.sample,
        error: null,
      },
      action.revision,
    );
  }
  return followUp(
    {
      ...state,
      inFlight: null,
      inFlightRevision: null,
      error: action.error,
    },
    action.revision,
  );
}

/** Read the engine result. No field here is computed by the viewer. */
export function sampleFromResult(result: VerificationResult): ScrubSample {
  const constraint = result.constraints[0];
  return {
    pose: {
      angleDeg: result.scenario.angle_deg,
      offsetMm: result.scenario.offset_mm,
    },
    gapMm: result.query.minimum_distance_mm,
    verdict: constraint?.verdict ?? null,
    thresholdMm: constraint?.threshold_mm ?? null,
    resultId: result.result_id,
    scope: result.scope.statement,
    relation: result.query.relation,
  };
}