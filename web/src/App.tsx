import { AppLayout, ContentLayout, Header, SpaceBetween, TopNavigation, Button } from "@cloudscape-design/components";
import { useEffect, useState } from "react";
import { DeterminismPanel, DeterminismProvider } from "./determinism/Determinism";
import { GuideProvider, GuideToggle, IntroStrip } from "./guide/Guide";
import { noteInputModality } from "./scrub";
import { useTheme } from "./theme/useTheme";
import { AdversaryView } from "./views/AdversaryView";
import { AnalyzeView } from "./views/AnalyzeView";
import { ExploreView } from "./views/ExploreView";

type ViewId = "analyze" | "adversary" | "explore";

const VIEWS: readonly { id: ViewId; label: string }[] = [
  { id: "analyze", label: "Analyze" },
  { id: "adversary", label: "AI adversary" },
  { id: "explore", label: "Stored poses" },
];

function viewFromAddress(hash: string, search: string): ViewId {
  const name = hash.replace(/^#\/?/, "");
  if (VIEWS.some((view) => view.id === name)) return name as ViewId;
  // An exported pose directory named in the address opens in the stored-pose view.
  return new URLSearchParams(search).has("pose") ? "explore" : "analyze";
}

export function App() {
  const theme = useTheme();
  const [view, setView] = useState<ViewId>(() =>
    viewFromAddress(window.location.hash, window.location.search),
  );

  useEffect(() => noteInputModality(), []);
  useEffect(() => {
    const onHash = () => setView(viewFromAddress(window.location.hash, window.location.search));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <GuideProvider>
      <DeterminismProvider>
        <div className="app-shell">
          <TopNavigation identity={{ href: "#analyze", title: "ToleranceArena" }} />
          <AppLayout
            navigationHide
            toolsHide
            contentType="default"
            content={
              <ContentLayout
                header={
                  <Header
                    variant="h1"
                    description="Measure the gap between two parts, sweep or search for a failure, and replay the evidence."
                    actions={
                      <SpaceBetween direction="horizontal" size="xs">
                        <GuideToggle />
                        <Button onClick={theme.toggle}>
                          {theme.mode === "dark" ? "Use light theme" : "Use dark theme"}
                        </Button>
                      </SpaceBetween>
                    }
                  >
                    Workbench
                  </Header>
                }
              >
                <SpaceBetween size="l">
                  <nav className="view-nav" aria-label="Workbench sections">
                    {VIEWS.map((entry) => (
                      <a
                        key={entry.id}
                        href={`#${entry.id}`}
                        aria-current={entry.id === view ? "page" : undefined}
                      >
                        {entry.label}
                      </a>
                    ))}
                  </nav>
                  <IntroStrip />
                  {view === "analyze" && <AnalyzeView theme={theme.mode} />}
                  {view === "adversary" && <AdversaryView />}
                  {view === "explore" && <ExploreView theme={theme.mode} />}
                  <DeterminismPanel />
                </SpaceBetween>
              </ContentLayout>
            }
          />
        </div>
      </DeterminismProvider>
    </GuideProvider>
  );
}
