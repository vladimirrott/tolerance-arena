import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@cloudscape-design/global-styles/index.css";
import "../theme/tokens.css";
import "../styles/app.css";
import "./demo.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { DemoApp } from "./DemoApp";

const root = document.getElementById("root");
if (!root) throw new Error("missing_root_element");

createRoot(root).render(
  <StrictMode>
    <DemoApp />
  </StrictMode>,
);
