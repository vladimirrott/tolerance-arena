import {
  Alert,
  AppLayout,
  Button,
  ContentLayout,
  Header,
  SpaceBetween,
  TopNavigation,
} from "@cloudscape-design/components";
import { useCallback, useEffect, useState } from "react";
import { assetUrl } from "./lib/assetUrl";
import { ManifestError, parseManifest, type Manifest } from "./manifest/parseManifest";
import { SceneCanvas } from "./scene/SceneCanvas";
import type { SceneApi } from "./scene/createScene";
import { useTheme } from "./theme/useTheme";

type ViewState =
  | { kind: "loading" }
  | { kind: "error"; code: string; message: string }
  | { kind: "ready"; manifest: Manifest };

class LoadError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "LoadError";
    this.code = code;
  }
}

function describeError(error: unknown): { code: string; message: string } {
  if (error instanceof ManifestError) {
    return { code: error.code, message: error.detail };
  }
  if (error instanceof Error) {
    const code = (error as Error & { code?: unknown }).code;
    return {
      code: typeof code === "string" ? code : "manifest_unavailable",
      message: error.message,
    };
  }
  return { code: "manifest_unavailable", message: String(error) };
}

function number(value: number): string {
  return String(value);
}

export function App() {
  const theme = useTheme();
  const [state, setState] = useState<ViewState>({ kind: "loading" });
  const [sceneApi, setSceneApi] = useState<SceneApi | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const response = await fetch(assetUrl("data/pose/manifest.json"));
        if (!response.ok) {
          throw new LoadError(
            "manifest_unavailable",
            `data/pose/manifest.json returned HTTP ${response.status}`,
          );
        }
        let raw: unknown;
        try {
          raw = await response.json();
        } catch {
          throw new LoadError("manifest_invalid_json", "the manifest is not valid JSON");
        }
        const manifest = parseManifest(raw);
        if (!cancelled) setState({ kind: "ready", manifest });
      } catch (error) {
        if (!cancelled) setState({ kind: "error", ...describeError(error) });
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const onReady = useCallback((api: SceneApi | null) => setSceneApi(api), []);
  const onSceneError = useCallback((code: string, message: string) => {
    setSceneApi(null);
    setState({ kind: "error", code, message });
  }, []);
  const pieceUrl = useCallback(
    (fileName: string) => assetUrl(`data/pose/${fileName}`),
    [],
  );

  const manifest = state.kind === "ready" ? state.manifest : null;
  const pose = manifest?.pose;

  return (
    <div className="app-shell">
      <TopNavigation
        identity={{ href: "#", title: "ToleranceArena" }}
      />
      <AppLayout
        navigationHide
        toolsHide
        contentType="default"
        content={
          <ContentLayout
            header={
              <Header
                variant="h1"
                description="One exported pose. The viewer draws the manifest and never computes a verdict."
                actions={
                  <SpaceBetween direction="horizontal" size="xs">
                    <Button onClick={theme.toggle}>
                      {theme.mode === "dark" ? "Use light theme" : "Use dark theme"}
                    </Button>
                    <Button
                      onClick={() => sceneApi?.resetCamera()}
                      disabled={!sceneApi}
                    >
                      Reset camera
                    </Button>
                  </SpaceBetween>
                }
              >
                Exported pose
              </Header>
            }
          >
            <SpaceBetween size="l">
              {state.kind === "loading" && (
                <div role="status" className="scene-status">
                  Loading manifest...
                </div>
              )}
              {state.kind === "error" && (
                <div role="alert">
                  <Alert type="error" header={`Cannot show the pose: ${state.code}`}>
                    {state.message}
                  </Alert>
                </div>
              )}
              {manifest && (
                <>
                  <div className="pose-line">
                    <span>Fixture: {pose?.fixture ?? "none"}</span>
                    <span>
                      Pose:{" "}
                      {pose
                        ? `${number(pose.angleDeg)} deg, ${number(pose.offsetMm)} mm`
                        : "none"}
                    </span>
                    <span>View unit: {manifest.viewFrame.unit}</span>
                  </div>
                  <div className="scene-frame">
                    <SceneCanvas
                      manifest={manifest}
                      pieceUrl={pieceUrl}
                      theme={theme.mode}
                      onReady={onReady}
                      onError={onSceneError}
                    />
                  </div>
                </>
              )}
            </SpaceBetween>
          </ContentLayout>
        }
      />
    </div>
  );
}
