/** Line icons in the mockup's style: 24px grid, stroke 1.7, round ends. */

import type { ReactNode } from "react";

const PATHS: Record<string, ReactNode> = {
  // one that hands work to several: an orchestrator
  lead: (
    <>
      <circle cx="6" cy="12" r="2.6" />
      <circle cx="18.5" cy="5" r="2" />
      <circle cx="18.5" cy="12" r="2" />
      <circle cx="18.5" cy="19" r="2" />
      <path d="M8.6 12h7.9M8.3 10.6c3.6-1 3.2-5.6 8.2-5.6M8.3 13.4c3.6 1 3.2 5.6 8.2 5.6" />
    </>
  ),
  list: <path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" />,
  archive: <path d="M4 5h16v4H4zM5.5 9v10h13V9M10 13h4" />,
  ask: <path d="M9 9a3 3 0 1 1 4.6 2.5c-1 .7-1.6 1.2-1.6 2.5M12 17.5h.01" />,
  home: (
    <>
      <path d="M4 11l8-7 8 7v9H4z" />
      <path d="M10 20v-6h4v6" />
    </>
  ),
  chat: <path d="M4 5h16v11H9l-5 4z" />,
  jobs: (
    <>
      <path d="M17 2l3 3-3 3" />
      <path d="M4 11V9a4 4 0 0 1 4-4h12" />
      <path d="M7 22l-3-3 3-3" />
      <path d="M20 13v2a4 4 0 0 1-4 4H4" />
    </>
  ),
  skills: (
    <>
      <path d="M5 4h10a4 4 0 0 1 4 4v12H9a4 4 0 0 1-4-4z" />
      <path d="M5 16a4 4 0 0 1 4-4h10" />
    </>
  ),
  learning: (
    <>
      <path d="M9 18h6M10 21h4" />
      <path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z" />
    </>
  ),
  memory: (
    <>
      <path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 3 3h1V4z" />
      <path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-3 3h-1V4z" />
    </>
  ),
  search: (
    <>
      <circle cx="11" cy="11" r="6" />
      <path d="M20 20l-4-4" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  // a painter's palette: the Themes screen
  themes: (
    <>
      <path d="M12 3.5a8.5 8.5 0 0 0 0 17c1.2 0 1.8-.8 1.8-1.7 0-1-.7-1.4-.7-2.3 0-1 .8-1.6 1.8-1.6h1.6a4 4 0 0 0 4-4c0-4.1-3.8-7.4-8.5-7.4z" />
      <path d="M7.5 11.5h.01M9.5 7.8h.01M14 7.3h.01M17 10.2h.01" />
    </>
  ),
  server: (
    <>
      <rect x="4" y="4" width="16" height="7" rx="2" />
      <rect x="4" y="13" width="16" height="7" rx="2" />
      <path d="M8 7.5h.01M8 16.5h.01" />
    </>
  ),
  // a cog (the sun-like rays read as brightness, not settings); outline after Lucide's (ISC)
  settings: (
    <>
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  sparkle: (
    <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" />
  ),
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  send: <path d="M5 12h13M13 6l6 6-6 6" />,
  check: <path d="M5 12l4 4 10-10" />,
  x: <path d="M6 6l12 12M18 6L6 18" />,
  mic: (
    <>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7" />
    </>
  ),
  keyboard: (
    <>
      <rect x="3" y="6" width="18" height="12" rx="2" />
      <path d="M7 10h.01M11 10h.01M15 10h.01M7 14h10" />
    </>
  ),
  stop: <rect x="7" y="7" width="10" height="10" rx="2" />,
  updown: <path d="M8 10l4-4 4 4M8 14l4 4 4-4" />,
  chevron: <path d="M9 6l6 6-6 6" />,
  clip: (
    <path d="M20 11.5l-7.8 7.8a5 5 0 0 1-7.1-7.1l8.2-8.2a3.3 3.3 0 0 1 4.7 4.7l-8.2 8.2a1.7 1.7 0 0 1-2.4-2.4l7.4-7.4" />
  ),
  image: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2.5" />
      <circle cx="9" cy="10" r="1.6" />
      <path d="M20 16l-5-5-8.5 8.5" />
    </>
  ),
  logout: <path d="M10 4H5v16h5M15 8l4 4-4 4M19 12H9" />,
  down: <path d="M6 9l6 6 6-6" />,
  terminal: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M7 9l3 3-3 3M12 15h5" />
    </>
  ),
  file: (
    <>
      <path d="M6 3h8l4 4v14H6z" />
      <path d="M14 3v4h4" />
    </>
  ),
  globe: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M4 12h16M12 4c2.5 2.5 2.5 13.5 0 16M12 4c-2.5 2.5-2.5 13.5 0 16" />
    </>
  ),
  plug: (
    <>
      <path d="M9 3v5M15 3v5M7 8h10v3a5 5 0 0 1-10 0z" />
      <path d="M12 16v5" />
    </>
  ),
  compress: (
    <path d="M4 9h16M4 15h16M12 3v4l-2-2M12 7l2-2M12 21v-4l-2 2M12 17l2 2" />
  ),
  bolt: <path d="M13 3L5 14h6l-1 7 8-11h-6z" />,
  fork: (
    <>
      <circle cx="6" cy="5" r="2" />
      <circle cx="6" cy="19" r="2" />
      <circle cx="18" cy="7" r="2" />
      <path d="M6 7v10M18 9v1a4 4 0 0 1-4 4H9a3 3 0 0 0-3 3" />
    </>
  ),
  copy: (
    <>
      <rect x="8" y="8" width="12" height="12" rx="2" />
      <path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" />
    </>
  ),
  shield: <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" />,
  lock: (
    <>
      <rect x="5" y="11" width="14" height="10" rx="2" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
    </>
  ),
  vault: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <circle cx="12" cy="12" r="3.5" />
      <path d="M12 8.5V7M12 17v-1.5M15.5 12H17M7 12h1.5" />
      <path d="M6 20v1.5M18 20v1.5" />
    </>
  ),
  card: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 10h18M7 15h4" />
    </>
  ),
  upload: (
    <>
      <path d="M12 16V4M7 9l5-5 5 5" />
      <path d="M5 20h14" />
    </>
  ),
  computer: (
    <>
      <rect x="3" y="4" width="18" height="12" rx="2" />
      <path d="M8 20h8M12 16v4" />
    </>
  ),
  key: (
    <>
      <circle cx="8" cy="15" r="4" />
      <path d="M11 12l8-8M16 7l2 2M14 9l2 2" />
    </>
  ),
  eye: (
    <>
      <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
      <circle cx="12" cy="12" r="3" />
    </>
  ),
  refresh: (
    <>
      <path d="M20 11a8 8 0 0 0-14.5-4.5L4 8" />
      <path d="M4 4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16" />
      <path d="M20 20v-4h-4" />
    </>
  ),
  branch: (
    <>
      <circle cx="6" cy="6" r="2" />
      <circle cx="6" cy="18" r="2" />
      <circle cx="18" cy="8" r="2" />
      <path d="M6 8v8M18 10c0 4-6 3-10 6" />
    </>
  ),
  folder: <path d="M3 6h6l2 2h10v11H3z" />,
  clock: (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 8v4l3 2" />
    </>
  ),
  minus: <path d="M5 12h14" />,
  fit: (
    <>
      <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
      <circle cx="12" cy="12" r="2.2" />
    </>
  ),
  trash: (
    <>
      <path d="M4 7h16M9 7V4h6v3" />
      <path d="M6 7l1 13h10l1-13" />
    </>
  ),
  pen: <path d="M4 20l4-1 11-11-3-3L5 16zM14 6l3 3" />,
  more: (
    <>
      <circle cx="6" cy="12" r="0.9" />
      <circle cx="12" cy="12" r="0.9" />
      <circle cx="18" cy="12" r="0.9" />
    </>
  ),
  pin: <path d="M9 4h6l-1.2 5.5L17 13H7l3.2-3.5zM12 13v7" />,
  expand: <path d="M6 7l5 5-5 5M12 7l5 5-5 5" />,
  info: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 11v5M12 8v.01" />
    </>
  ),
  play: <path d="M7 5l12 7-12 7z" />,
  pause: <path d="M8 5v14M16 5v14" />,
  calendar: (
    <>
      <rect x="4" y="5" width="16" height="15" rx="2" />
      <path d="M4 10h16M9 3v4M15 3v4" />
    </>
  ),
  artifact: (
    <>
      <path d="M7 3h7l5 5v13H7z" />
      <path d="M14 3v5h5M4 7v14h11" />
    </>
  ),
  page: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
      <path d="M3.5 9h17M7 6.8h.01M9.5 6.8h.01" />
    </>
  ),
  shape: (
    <>
      <circle cx="8.5" cy="9" r="4.5" />
      <path d="M12 20l4-7 4 7z" />
    </>
  ),
  doc: (
    <>
      <path d="M6 3h9l4 4v14H6z" />
      <path d="M9 11h7M9 14.5h7M9 18h4" />
    </>
  ),
  code: <path d="M9 7l-5 5 5 5M15 7l5 5-5 5" />,
  download: <path d="M12 4v11M7 10.5l5 5 5-5M5 20h14" />,
  film: (
    <>
      <rect x="3.5" y="5" width="17" height="14" rx="2" />
      <path d="M7.5 5v14M16.5 5v14M3.5 9.5h4M3.5 14.5h4M16.5 9.5h4M16.5 14.5h4" />
    </>
  ),
  paste: (
    <>
      <rect x="5.5" y="5" width="13" height="16" rx="2" />
      <path d="M9 3.5h6v3H9zM9 12h6M9 15.5h4" />
    </>
  ),
  external: <path d="M14 4h6v6M20 4l-9 9M18 14v6H4V6h6" />,
  back: <path d="M15 6l-6 6 6 6" />,
};

export type IconName = keyof typeof PATHS;

export function Icon({
  name,
  small,
  className,
}: {
  name: string;
  small?: boolean;
  className?: string;
}) {
  return (
    <svg
      className={`ic${small ? " s" : ""}${className ? ` ${className}` : ""}`}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name] ?? PATHS.bolt}
    </svg>
  );
}

/** The icon a tool row gets, by tool name. */
export function toolIcon(name: string): string {
  if (name === "terminal" || name === "process" || name === "pc_run") return "terminal";
  if (/file|patch|search_files/.test(name)) return "file";
  if (/web|browser|fetch/.test(name)) return "globe";
  if (name.startsWith("mcp")) return "plug";
  if (name.startsWith("memory")) return "memory";
  if (name.startsWith("skill")) return "skills";
  return "bolt";
}

/** Gary's logo: a G made of dots (5x7), dark on orange, matching the dot charts. */
const G_DOTS: [number, number][] = [
  [1, 0],
  [2, 0],
  [3, 0],
  [0, 1],
  [4, 1],
  [0, 2],
  [0, 3],
  [2, 3],
  [3, 3],
  [4, 3],
  [0, 4],
  [4, 4],
  [0, 5],
  [4, 5],
  [1, 6],
  [2, 6],
  [3, 6],
];

export function DottedG({ size = 11 }: { size?: number }) {
  const step = size / 5;
  const dot = step * 0.73;
  const pad = (step - dot) / 2;
  return (
    <svg
      viewBox={`0 0 ${size} ${step * 7}`}
      width={size}
      height={step * 7}
      aria-hidden="true"
    >
      {G_DOTS.map(([x, y]) => (
        <rect
          key={`${x}-${y}`}
          x={x * step + pad}
          y={y * step + pad}
          width={dot}
          height={dot}
          rx={dot / 4}
          style={{ fill: "var(--on-logo)" }}
        />
      ))}
    </svg>
  );
}

export function Spinner() {
  return <i className="sp" aria-label="running" />;
}
