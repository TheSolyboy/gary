import "@fontsource/plus-jakarta-sans/400.css";
import "@fontsource/plus-jakarta-sans/600.css";
import "@fontsource/geist-mono/400.css";
import "./pc.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { PcWindow } from "./PcWindow";
import { shell } from "./shell";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PcWindow shell={shell} />
  </StrictMode>,
);
