/**
 * Every sentence the Guide layer shows lives in this file, so a reviewer reads all of it in one
 * place. No number appears here: counts, limits, gaps and rates come from the API.
 */

export const GUIDE_IDEA =
  "A verifier measures the gap between two parts with a CAD kernel. An optional AI analyst only proposes poses to try. The kernel decides what every pose reads.";

/** Shown on the AI adversary view at all times. The view checks the API still agrees with it. */
export const FIXED_LINE =
  "One model, one fixture. On ordinary boxes the model does no better than a grid.";

export const FIXED_LINE_WARNING =
  "The records no longer agree with this line: the API reports the analyst interval above the best registered baseline on ordinary boxes. Read the table before you rely on the line.";

export const ADVERSARY_INTRO =
  "A language model proposes the first poses through a typed tool gateway, and in the hybrid arm a Nelder-Mead search chooses the rest. The kernel measures every pose and decides every verdict.";

export const LIVE_RUN_COMMAND =
  "GROQ_API_KEY=... .venv/bin/python scripts/analyst_live_run.py --hybrid --out runs/analyst-live.json";

export const GUIDE_STEPS: readonly { title: string; text: string }[] = [
  { title: "Choose a mechanism", text: "Pick a built-in mechanism or a STEP sample and read its declared requirement." },
  { title: "Run a sweep or a search", text: "Measure one pose, let a bounded search look for a failure, or, for the families and the STEP samples, measure a grid of poses." },
  { title: "Read the evidence and replay it", text: "Read the verdict and its scope, then measure the stored pose again." },
];

export interface SectionCopy {
  /** What this section is. */
  what: string;
  /** What to do next. */
  next: string;
  /** How to read what it shows. */
  read: string;
  /** What was not checked. Present for every section that shows a result. */
  scope?: string;
}

export const SECTION_IDS = [
  "analyze.choose",
  "analyze.declared",
  "analyze.analysis",
  "analyze.progress",
  "runs.list",
  "results.verdict",
  "results.map",
  "results.scene",
  "results.findings",
  "results.replay",
  "results.export",
  "adversary.needle",
  "adversary.hybrid",
  "adversary.evidence",
  "adversary.recorded",
  "adversary.live",
  "determinism.panel",
] as const;

export type SectionId = (typeof SECTION_IDS)[number];

export const SECTION_COPY: Record<SectionId, SectionCopy> = {
  "analyze.choose": {
    what: "This is the list of mechanisms the engine can analyze. Each card names the two parts whose gap is checked.",
    next: "Select one card. The declared box below updates to match it.",
    read: "A card marked sample comes from a committed STEP file and its sidecar. A family card is built from named parameters. A STEP file of your own is not read in the browser: use arena assembly with --sidecar in a terminal.",
  },
  "analyze.declared": {
    what: "This box shows what the mechanism declares: the checked pair, the requirement, the joint range and the deviation range.",
    next: "Read the requirement first. It is the line the gap must stay above.",
    read: "The values are read from the family table or the sidecar. You cannot edit them here.",
  },
  "analyze.analysis": {
    what: "Choose how to measure: one pose, a bounded search for a failure, or, for the families and the STEP samples, a grid of poses (a sweep).",
    next: "Press Start. A run measures real poses with the kernel and stores its evidence.",
    read: "A sweep checks the grid points you chose and nothing between them. A search spends its budget on poses it picks.",
    scope: "Only the pair named above is checked. Other parts, other poses and other mechanisms are not.",
  },
  "analyze.progress": {
    what: "This line counts the kernel queries of the active run: one per pose for a sweep or a single pose, one per request for a search.",
    next: "Wait for the run to finish, or cancel it. A cancelled search keeps its ledger and any confirmed violation. A cancelled sweep or single pose keeps no measured pose.",
    read: "The count rises each time the kernel returns an answer or an error. A query that times out is counted and measures no gap. The verdict reports the poses that were measured and the queries that failed.",
  },
  "runs.list": {
    what: "Every run stored in the run directory, newest first.",
    next: "Open a past run to read its verdict, replay it or export its files.",
    read: "A run that was active when the server stopped shows as interrupted. It carries no verdict.",
  },
  "results.verdict": {
    what: "The verdict header states what the run found and how much it checked.",
    next: "Read the scope line before you rely on the verdict.",
    read: "A violation means a measured pose is below the requirement. No violation found means none of the checked poses was.",
    scope: "The scope line lists exactly what was checked. Anything it does not list was not checked.",
  },
  "results.map": {
    what: "The map shows the measured gap for each pose of the sweep.",
    next: "Find the cells marked violated, then open the finding for that pose.",
    read: "Each cell is one measured pose. A cell shows the gap the kernel returned, and its text states the verdict.",
    scope: "Poses between the cells were not measured. The map says nothing about them.",
  },
  "results.scene": {
    what: "The 3D view shows the parts at the focus pose of this run, with the measured gap drawn as a ribbon.",
    next: "Orbit the view and switch parts on or off. Use Reset camera to start again.",
    read: "The ribbon joins the two witness points, the closest points on the two parts.",
    scope: "The view shows one pose. It does not show the motion between poses.",
  },
  "results.findings": {
    what: "A finding is a pose where the measured gap fell below the requirement.",
    next: "Replay the run to measure the finding again.",
    read: "Each finding lists the pose, the gap, the threshold, the reason codes and the witness points.",
    scope: "No finding means no violation among the checked poses. It does not mean none exists.",
  },
  "results.replay": {
    what: "Replay measures the stored pose again and compares it with the stored result.",
    next: "Press Replay run. A match means the same pose reads the same gap within the stated tolerance.",
    read: "The stored and replayed values sit side by side with the tolerance used. For a single pose or a sweep, replay measures the mechanism the catalog holds now and does not check that this is the design the run measured. For a search it re-checks the stored sources.",
    scope: "Replay checks the stored pose only. It does not search for new failures.",
  },
  "results.export": {
    what: "The files of this run: result, ledger, report and the 3D meshes.",
    next: "Download the files you need. The report page explains each one.",
    read: "Every file is stored in the run directory on this machine.",
  },
  "adversary.needle": {
    what: "A needle is a failure that hides in a narrow pose region. A grid with a coarse step can step over it.",
    next: "Read the recorded result below, then open the recorded run to see the poses one by one.",
    read: "A hit means a run found the failing pose. The interval shows how far the rate can move with so few runs, if the runs were independent. Runs on one box are not, so the real range is wider.",
    scope: "The numbers come from recorded runs of one model on one fixture. They do not describe other models or mechanisms.",
  },
  "adversary.hybrid": {
    what: "The hybrid asks the model for one proposal, then spends the rest of a fixed pose budget on a local search that starts from the best pose of the model's call.",
    next: "Compare its row with the baselines in the recorded result, the sequential optimiser included.",
    read: "The model only proposes where to look. The kernel measures every pose and decides every verdict.",
  },
  "adversary.evidence": {
    what: "The results of every recorded rung, with the limits that apply to them.",
    next: "Open the section to see the ordinary boxes, the earlier rungs and the stated limits.",
    read: "Rates carry Wilson intervals. A run-level rate counts runs, and a box-level rate counts boxes.",
    scope: "Campaigns differ between rungs. Compare rates inside one rung only.",
  },
  "adversary.recorded": {
    what: "This view replays one recorded run of the full analyst loop from the committed records. It is not a run of the hybrid arm.",
    next: "Step through the poses in order.",
    read: "Each step shows the pose the analyst proposed and the verdict and gap the kernel returned for it.",
    scope: "It is a recording. Nothing in this view calls a model or the kernel. It claims no rate and no advantage over numerical search.",
  },
  "adversary.live": {
    what: "A live run calls a hosted model with your own key and spends quota.",
    next: "Start it from the terminal. The browser never takes a key.",
    read: "This control stays disabled in the browser.",
  },
  "determinism.panel": {
    what: "This panel lists which steps give the same result every time and which do not.",
    next: "Look for the badge next to a result. It names the class and gives the reason.",
    read: "A nondeterministic proposal can change which poses are measured. It cannot change what a measured pose reads.",
  },
};

export interface TermCopy {
  term: string;
  definition: string;
}

export const TERMS: readonly TermCopy[] = [
  { term: "pose", definition: "One position of the mechanism: a joint value and a deviation of one part." },
  { term: "gap", definition: "The smallest distance between the two checked parts at a pose, measured by the kernel." },
  { term: "requirement", definition: "The rule the gap must meet, for example a minimum clearance between two parts." },
  { term: "sweep", definition: "A grid of poses measured one after the other. It covers the grid points and nothing between them." },
  { term: "search", definition: "A bounded hunt for a failing pose. It spends a fixed budget of measurements on poses it chooses." },
  { term: "replay", definition: "Measuring a stored pose again and comparing it with the stored result." },
  { term: "witness points", definition: "The two closest points, one on each part, that the gap joins." },
  { term: "gap map", definition: "A picture of the measured gap over the poses of a grid." },
  { term: "verdict", definition: "The classification of one measured pose against the requirement: satisfied, violated or indeterminate." },
  { term: "seed", definition: "A whole number that fixes the random choices of a search. With the same inputs, the same seed gives the same poses unless a query fails or the wall-time cap stops the run." },
  { term: "needle", definition: "A failure that hides in a narrow region of poses, so a grid with a coarse step can step over it." },
  { term: "budget", definition: "The most evaluation credits a search may spend before it stops. A credit pays for one kernel measurement, a repeated pose or the confirmation of a violation." },
];

export function termDefinition(term: string): string | undefined {
  return TERMS.find((entry) => entry.term === term.toLowerCase())?.definition;
}

export const GUIDE_LABELS = {
  toggle: "Guide",
  aboutSection: "About this section",
  introTitle: "How this workbench works",
  determinismTitle: "What is deterministic",
  determinismIntro:
    "Each statement below comes from the engine code and its records. The badge next to a result uses the same wording.",
} as const;

export const BADGE_LABELS = {
  deterministic: "Deterministic",
  depends_on_model: "Depends on the model",
  depends_on_environment: "Depends on the machine",
} as const;

export const ARTIFACT_NOTES: Record<string, string> = {
  "run.json": "The run record: request, status and the files below.",
  "result.json": "The stored result of the focus pose.",
  "sweep.json": "Every pose of the sweep with its result.",
  "ledger.json": "The search ledger: every credit the search spent.",
  "counterexample.json": "The stored failing pose and the rule replay uses.",
  "evidence-manifest.json": "Hashes of every evidence file.",
  "scenario.json": "The failing pose as a scenario.",
  "bundle-specification.json": "The declared problem the search ran on.",
  "provenance.json": "Where the assembly came from, with hashes.",
  "events.jsonl": "The search events in order.",
  "report.md": "A written report generated from the stored result.",
  "mesh-manifest.json": "The 3D scene description: parts, units and the pose.",
};

export const RESULT_LABELS = {
  scopeTitle: "Scope",
  replayButton: "Replay run",
  exportTitle: "Export evidence",
  findingsNone: "No finding: no checked pose fell below the requirement.",
  mapStoredNote: "Stored lattice of the built-in pin. It was measured once and is not this run.",
} as const;
