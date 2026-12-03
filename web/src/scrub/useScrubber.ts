import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  evaluatePose,
  type VerificationResult,
} from "../api/client";
import {
  INITIAL_SCRUB_STATE,
  reduceScrub,
  sampleFromResult,
  type Pose,
  type ScrubAction,
  type ScrubError,
  type ScrubState,
} from "./scrubState";

export type EvaluateFn = (
  angleDeg: number,
  offsetMm: number,
) => Promise<VerificationResult>;

export interface ScrubberState {
  state: ScrubState;
  request: (pose: Pose) => void;
}

function describeError(error: unknown): ScrubError {
  if (error instanceof ApiError) {
    return { code: error.code, message: error.message };
  }
  if (error instanceof Error) {
    const code = (error as Error & { code?: unknown }).code;
    return {
      code: typeof code === "string" ? code : "evaluate_failed",
      message: error.message,
    };
  }
  return { code: "evaluate_failed", message: String(error) };
}

/** The one-query-in-flight binding between the reducer and the evaluate route. */
export function useScrubber(evaluate: EvaluateFn = evaluatePose): ScrubberState {
  const [state, setState] = useState<ScrubState>(INITIAL_SCRUB_STATE);
  const stateRef = useRef(state);
  const evaluateRef = useRef(evaluate);
  const mounted = useRef(true);
  stateRef.current = state;
  evaluateRef.current = evaluate;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const apply = useCallback((action: ScrubAction) => {
    const transition = reduceScrub(stateRef.current, action);
    stateRef.current = transition.state;
    if (mounted.current) setState(transition.state);
    const pose = transition.send;
    const revision = transition.state.inFlightRevision;
    if (pose === null || revision === null) return;
    void evaluateRef.current(pose.angleDeg, pose.offsetMm).then(
      (result) => {
        if (mounted.current) {
          apply({ type: "resolve", revision, sample: sampleFromResult(result) });
        }
      },
      (error: unknown) => {
        if (mounted.current) {
          apply({ type: "reject", revision, error: describeError(error) });
        }
      },
    );
  }, []);

  const request = useCallback(
    (pose: Pose) => {
      apply({ type: "request", pose });
    },
    [apply],
  );

  return { state, request };
}