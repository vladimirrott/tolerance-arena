import type { RunStatus } from "../api/client";
import { formatGap, formatNumber } from "./formatNumber";

export type OutcomeTone = "violation" | "clear" | "unknown" | "error" | "cancelled" | "running";

export interface Outcome {
  tone: OutcomeTone;
  headline: string;
  facts: string[];
  /** The scope sentence exactly as the API states it, or null when the run has none. */
  scope: string | null;
}

export function formatPoses(count: number): string {
  return `${count} ${count === 1 ? "pose" : "poses"}`;
}

type Summary = NonNullable<RunStatus["summary"]>;

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** The kernel queries that came back with no gap, said apart from the poses that were measured. */
function failureFacts(summary: Summary): string[] {
  const failed = summary.kernel_failures ?? 0;
  if (failed === 0) return [];
  return [`${plural(failed, "kernel query", "kernel queries")} failed and measured no gap.`];
}

function measuredFacts(summary: Summary, analysis: string | null): string[] {
  const facts: string[] = [];
  if (summary.minimum_gap_mm !== null) {
    facts.push(
      `Smallest measured gap: ${formatGap(summary.minimum_gap_mm)} mm against a requirement of ${formatNumber(summary.threshold_mm)} mm.`,
    );
  }
  const violated = summary.violated === null ? "" : `, ${summary.violated} violated`;
  facts.push(`${formatPoses(summary.measured ?? summary.poses)} measured${violated}.`);
  // A search pays one credit for every request, so its credits are not its poses.
  if (analysis === "search") {
    facts.push(
      `${plural(summary.poses, "evaluation credit", "evaluation credits")} spent (confirmations, repeats from the cache and failed kernel queries cost one each).`,
    );
  }
  facts.push(...failureFacts(summary));
  return facts;
}

/**
 * The header of a finished run. The words are fixed labels. Every number and the scope sentence
 * come from the run status the API returned; nothing is computed here.
 */
export function describeOutcome(status: RunStatus): Outcome {
  const { summary, progress } = status;
  if (status.status === "running") {
    return { tone: "running", headline: "Measuring", facts: [], scope: null };
  }
  if (status.status === "cancelled" && status.conclusion === "failure_found" && summary) {
    // A pose that violated the requirement stays a measured violation after the run is stopped.
    return {
      tone: "violation",
      headline: "Run cancelled, but it already found a violation",
      facts: measuredFacts(summary, status.analysis),
      scope: status.scope,
    };
  }
  if (status.status === "cancelled") {
    const measured = summary?.measured ?? progress?.measured ?? 0;
    // A search saves its ledger at every credit. A sweep and a single pose store nothing until they end.
    const keepsNothing = status.analysis === "sweep" || status.analysis === "verify";
    return {
      tone: "cancelled",
      headline: "Run cancelled: no verdict",
      facts: [
        `${formatPoses(measured)} measured before the stop.`,
        ...(summary ? failureFacts(summary) : []),
        ...(keepsNothing ? ["A cancelled sweep or single pose stores none of them."] : []),
      ],
      scope: status.scope,
    };
  }
  if (status.status === "failed" || status.status === "interrupted") {
    const facts = status.error ? [`${status.error.code}: ${status.error.message}`] : [];
    return {
      tone: "error",
      headline:
        status.status === "failed"
          ? "No verdict: the run failed"
          : "No verdict: the run was interrupted",
      facts,
      scope: null,
    };
  }
  if (summary?.native_error) {
    return {
      tone: "error",
      headline: "No verdict: the kernel query failed",
      facts: [`${summary.native_error}: ${summary.native_detail ?? "no detail"}`],
      scope: status.scope,
    };
  }
  const facts = summary ? measuredFacts(summary, status.analysis) : [];
  const tone: OutcomeTone =
    status.conclusion === "failure_found"
      ? "violation"
      : status.conclusion === "no_failure_found"
        ? "clear"
        : "unknown";
  const headline =
    tone === "violation"
      ? "Violation found"
      : tone === "clear"
        ? "No violation found in what was checked"
        : "Inconclusive: at least one pose could not be judged";
  return { tone, headline, facts, scope: status.scope };
}
