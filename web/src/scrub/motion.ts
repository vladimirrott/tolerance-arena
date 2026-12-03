export const MOTION_MIN_MS = 150;
export const MOTION_MAX_MS = 300;
export const MOTION_DURATION_MS = 200;
export const MOTION_EASE = "cubic-bezier(0.23, 1, 0.32, 1)";
export const MOTION_START_SCALE = 0.95;
export const HANDOFF_NAME = "dsm-finding-handoff";

export type TransitionKind = "shared" | "crossfade" | "instant" | "none";

interface ViewTransitionLike {
  finished: Promise<void>;
}

type DocumentWithViewTransition = Document & {
  startViewTransition?: (callback: () => void) => ViewTransitionLike;
};

let keyboardModality = false;

/** Track whether the last interaction was a Tab key, so keyboard actions do not animate. */
export function noteInputModality(doc: Document = document): () => void {
  keyboardModality = false;
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Tab") keyboardModality = true;
  };
  const onPointerDown = () => {
    keyboardModality = false;
  };
  doc.addEventListener("keydown", onKeyDown, true);
  doc.addEventListener("pointerdown", onPointerDown, true);
  return () => {
    doc.removeEventListener("keydown", onKeyDown, true);
    doc.removeEventListener("pointerdown", onPointerDown, true);
  };
}

export function keyboardModalityActive(): boolean {
  return keyboardModality;
}

export function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function crossfade(element: HTMLElement | null): void {
  if (!element) return;
  if (typeof element.animate === "function") {
    element.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: MOTION_DURATION_MS,
      easing: MOTION_EASE,
    });
    return;
  }
  element.classList.remove("motion-crossfade");
  element.classList.add("motion-crossfade");
  element.addEventListener("animationend", () => element.classList.remove("motion-crossfade"), {
    once: true,
  });
}

/** Run one state change with a shared element, a crossfade or an instant change. */
export function runSharedTransition(
  update: () => void,
  doc: Document = document,
  reduced: boolean = prefersReducedMotion(),
  keyboard: boolean = keyboardModalityActive(),
): Exclude<TransitionKind, "none"> {
  if (reduced || keyboard) {
    update();
    return "instant";
  }
  const viewDocument = doc as DocumentWithViewTransition;
  if (typeof viewDocument.startViewTransition === "function") {
    viewDocument.startViewTransition(update);
    return "shared";
  }
  update();
  crossfade(doc.documentElement);
  return "crossfade";
}

/**
 * Move the first finding into the scene frame. The old snapshot names the finding and the new
 * snapshot names the scene, so the browser animates one shared element.
 */
export function handoffFindingToScene(
  doc: Document = document,
  reduced: boolean = prefersReducedMotion(),
  keyboard: boolean = keyboardModalityActive(),
): TransitionKind {
  const source = doc.querySelector<HTMLElement>(".finding");
  const target = doc.querySelector<HTMLElement>(".scene-frame");
  if (!source || !target) return "none";
  if (reduced || keyboard) return "instant";
  const viewDocument = doc as DocumentWithViewTransition;
  if (typeof viewDocument.startViewTransition !== "function") {
    crossfade(target);
    return "crossfade";
  }
  const previousSource = source.style.viewTransitionName;
  const previousTarget = target.style.viewTransitionName;
  source.style.viewTransitionName = HANDOFF_NAME;
  target.style.viewTransitionName = "none";
  const restore = () => {
    source.style.viewTransitionName = previousSource;
    target.style.viewTransitionName = previousTarget;
  };
  let transition: ViewTransitionLike;
  try {
    transition = viewDocument.startViewTransition(() => {
      source.style.viewTransitionName = "none";
      target.style.viewTransitionName = HANDOFF_NAME;
    });
  } catch {
    restore();
    crossfade(target);
    return "crossfade";
  }
  void transition.finished.then(restore, restore);
  return "shared";
}