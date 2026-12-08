import "@fontsource/plus-jakarta-sans/400.css";
import "@fontsource/plus-jakarta-sans/500.css";
import "@fontsource/plus-jakarta-sans/600.css";
import "@fontsource/plus-jakarta-sans/700.css";
import "@fontsource/geist-mono/400.css";
import "@fontsource/geist-mono/500.css";
import "@fontsource/doto/latin-900.css";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { applyMotion } from "./lib/motion";
import { watchHoverSweeps } from "./lib/sweep";
import { WEB } from "./lib/target";
import { WebApp } from "./web/WebApp";

// CSS animations follow the Motion setting from the first frame
applyMotion();
// the main buttons get a pixel sweep under a mouse
watchHoverSweeps();

// One of the two is left out of each build: WEB is known when Vite builds.
const render = () =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>{WEB ? <WebApp /> : <App />}</StrictMode>,
  );

// The demo answers the app's requests itself before the app makes any. The mode is written out
// here (not DEMO from lib/target) so the other builds leave the demo's chunk out entirely.
if (import.meta.env.MODE === "demo") void import("./demo/mock").then((demo) => demo.installDemo()).then(render);
else render();
