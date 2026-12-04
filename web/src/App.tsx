import { AppLayout, ContentLayout, Header, SpaceBetween, TopNavigation, Button } from "@cloudscape-design/components";
import { useEffect, useState, type ReactNode } from "react";
import { AdversaryPanel } from "./adversary/AdversaryPanel";
import { AnalyzePanel } from "./analyze/AnalyzePanel";
import { EvidencePanel } from "./evidence/EvidencePanel";
import { DeterminismPanel } from "./guide/DeterminismPanel";
import { DeterminismProvider } from "./guide/DeterminismProvider";
import { GuideToggle, IntroStrip } from "./guide/Guide";
import { GuideProvider } from "./guide/GuideProvider";
import { noteInputModality } from "./scrub";
import { useTheme } from "./theme/useTheme";
import type { ThemeMode } from "./theme/useTheme";

/**
 * The shell contract of the workbench. This file owns the page frame; each section below owns its
 * own folder and is mounted exactly once, here.
 *
 *   id         address       component                          folder (owner of its files)
 *   analyze    #analyze      AnalyzePanel   ({ theme })         web/src/analyze/
 *   adversary  #adversary    AdversaryPanel ()                  web/src/adversary/
 *   evidence   #evidence     EvidencePanel  ({ theme })         web/src/evidence/
 *
 * Around the active section the shell mounts, in this order: GuideProvider and DeterminismProvider
 * (context for every section), the header with GuideToggle and the theme button, the section nav,
 * IntroStrip (on Analyze only: the other sections lead with their own result), the active section,
 * DeterminismPanel. Sections read the guide through
 * `web/src/guide/` (GuideProvider, Guide, DeterminismBadge, copy.ts) and the server through
 * `web/src/api/` (see docs/ui-api-contract.md). A section never mounts another section and never
 * touches the shell, the theme tokens (`web/src/theme/tokens.css`) or `web/src/styles/`.
 */
export type SectionId = "analyze" | "adversary" | "evidence";

interface Section {
  id: SectionId;
  label: string;
  /** What the section renders. The theme mode is passed so a 3D view can follow it. */
  mount: (theme: ThemeMode) => ReactNode;
}

const SECTIONS: readonly Section[] = [
  { id: "analyze", label: "Analyze", mount: (theme) => <AnalyzePanel theme={theme} /> },
  { id: "adversary", label: "AI adversary", mount: () => <AdversaryPanel /> },
  { id: "evidence", label: "Evidence", mount: (theme) => <EvidencePanel theme={theme} /> },
];

function sectionFromAddress(hash: string, search: string): SectionId {
  const name = hash.replace(/^#\/?/, "");
  const found = SECTIONS.find((section) => section.id === name);
  if (found) return found.id;
  // An exported pose directory named in the address opens in the evidence section.
  return new URLSearchParams(search).has("pose") ? "evidence" : "analyze";
}

export function App() {
  const theme = useTheme();
  const [active, setActive] = useState<SectionId>(() =>
    sectionFromAddress(window.location.hash, window.location.search),
  );

  useEffect(() => noteInputModality(), []);
  useEffect(() => {
    const onHash = () => setActive(sectionFromAddress(window.location.hash, window.location.search));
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
                    {SECTIONS.map((entry) => (
                      <a
                        key={entry.id}
                        href={`#${entry.id}`}
                        aria-current={entry.id === active ? "page" : undefined}
                      >
                        {entry.label}
                      </a>
                    ))}
                  </nav>
                  {active === "analyze" && <IntroStrip />}
                  {SECTIONS.find((entry) => entry.id === active)?.mount(theme.mode)}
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
