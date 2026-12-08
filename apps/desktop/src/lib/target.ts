/**
 * Which build this is. The desktop app (Tauri, and the dev server) is the default; `vite build
 * --mode web` makes the web UI that gary serve hands out under `/`: the same screens, chat
 * included, signed in with a session cookie instead of a saved token and updated with the daemon
 * instead of by itself. Vite replaces the mode at build time, so the code only one of them uses
 * is left out of the other. Keep every branch on it to those differences (sign-in, transport,
 * updates).
 */
export const WEB: boolean = import.meta.env.MODE === "web" || import.meta.env.MODE === "demo";
// `--mode demo` is the web UI too, with a made-up Gary inside the page (src/demo, main.tsx).
