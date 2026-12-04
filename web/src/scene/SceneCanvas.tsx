import { useEffect, useId, useRef, useState } from "react";
import type { Manifest } from "../manifest/parseManifest";
import type { ThemeMode } from "../theme/useTheme";
import { createScene, type SceneApi } from "./createScene";
import type { StoredGap } from "./gapLabel";
import type { Point3 } from "./placePiece";

interface SceneCanvasProps {
  manifest: Manifest;
  pieceUrl: (fileName: string) => string;
  theme: ThemeMode;
  witnessPoints?: readonly Point3[] | null;
  minimumClearanceMm?: number | null;
  verdict?: string | null;
  storedGap?: StoredGap | null;
  /** The workbench framing: a tight shot and a thick gap ribbon. The static demo leaves it off. */
  workbench?: boolean;
  onReady: (api: SceneApi | null) => void;
  onError: (code: string, message: string) => void;
}

export function SceneCanvas({
  manifest,
  pieceUrl,
  theme,
  witnessPoints = null,
  minimumClearanceMm = null,
  verdict = null,
  storedGap = null,
  workbench = false,
  onReady,
  onError,
}: SceneCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const hintId = useId();
  const apiRef = useRef<SceneApi | null>(null);
  const [ready, setReady] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const readyRef = useRef(onReady);
  const errorRef = useRef(onError);
  const themeRef = useRef(theme);
  const witnessRef = useRef(witnessPoints);
  const gapRef = useRef(storedGap);
  gapRef.current = storedGap;
  const clearanceRef = useRef({ minimumClearanceMm, verdict });
  readyRef.current = onReady;
  errorRef.current = onError;
  themeRef.current = theme;
  witnessRef.current = witnessPoints;
  clearanceRef.current = { minimumClearanceMm, verdict };

  useEffect(() => {
    let cancelled = false;
    const canvas = canvasRef.current;
    if (!canvas) return;
    setReady(false);
    setFailure(null);

    createScene({ canvas, manifest, pieceUrl, theme, workbench })
      .then((api) => {
        if (cancelled) {
          api.dispose();
          return;
        }
        apiRef.current = api;
        api.setTheme(themeRef.current);
        api.setWitnessPoints?.(witnessRef.current);
        api.setStoredGap?.(gapRef.current);
        api.setClearance?.(clearanceRef.current.minimumClearanceMm, clearanceRef.current.verdict);
        setReady(true);
        readyRef.current(api);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const code =
          typeof (error as { code?: unknown })?.code === "string"
            ? (error as { code: string }).code
            : "scene_failed";
        const message = error instanceof Error ? error.message : String(error);
        setReady(false);
        setFailure(code);
        errorRef.current(code, message);
      });

    return () => {
      cancelled = true;
      apiRef.current?.dispose();
      apiRef.current = null;
      setReady(false);
      readyRef.current(null);
    };
    // The scene is rebuilt only when the manifest or the piece URLs change.
    // Theme changes go through the API so the meshes are not fetched again.
  }, [manifest, pieceUrl, workbench]);

  useEffect(() => {
    apiRef.current?.setTheme(theme);
  }, [theme]);

  useEffect(() => {
    apiRef.current?.setWitnessPoints?.(witnessPoints);
  }, [witnessPoints]);

  useEffect(() => {
    apiRef.current?.setStoredGap?.(storedGap);
  }, [storedGap?.distanceMm, storedGap?.resultId, storedGap?.requirementMm]);

  useEffect(() => {
    apiRef.current?.setClearance?.(minimumClearanceMm, verdict);
  }, [minimumClearanceMm, verdict]);

  return (
    <>
      <canvas
        ref={canvasRef}
        className="scene-canvas"
        data-testid="scene-canvas"
        data-ready={ready ? "true" : "false"}
        tabIndex={0}
        role="img"
        aria-describedby={hintId}
        aria-label={`3D view of the exported ${
          manifest.assembly
            ? `parts: ${manifest.pieces.map((piece) => piece.name).join(", ")}`
            : "pin and obstacle"
        }.`}
      />
      {failure !== null && (
        <p className="scene-unavailable" role="status" data-scene-unavailable>
          The 3D view is not available ({failure}). The verdict, the numbers and the files on this page do not depend on it.
        </p>
      )}
      <span id={hintId} className="scene-hint">
        Drag to orbit, scroll to zoom. With the keyboard, the arrow keys move the view and Shift with an arrow key
        orbits it.
      </span>
    </>
  );
}
