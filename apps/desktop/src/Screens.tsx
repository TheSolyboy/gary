/** The screens, by route: the same in the desktop app and the web UI. */

import { Shell } from "./components/Shell";
import type { Connection, Health, Status } from "./lib/api";
import { useRoute } from "./lib/context";
import { Chat } from "./screens/Chat";
import { GaryPage } from "./screens/Gary";
import { Home } from "./screens/Home";
import { Orchestrators } from "./screens/Orchestrators";
import { Jobs } from "./screens/Jobs";
import { Learning } from "./screens/Learning";
import { MemoryScreen } from "./screens/Memory";
import { Settings } from "./screens/Settings";
import { Skills } from "./screens/Skills";
import { Vault } from "./screens/Vault";
import { Computer } from "./screens/Computer";
import { Artifacts } from "./screens/Artifacts";
import { Themes } from "./screens/Themes";

export function Screens({
  onConnected,
  expires,
}: {
  /** The app: a new connection saved in Settings. */
  onConnected?: (connection: Connection, health: Health, status: Status) => void;
  /** The web UI: when its session cookie runs out (Unix seconds). */
  expires?: number;
}) {
  const [route, go] = useRoute();
  return (
    <Shell route={route} go={go}>
      {route.name === "home" && <Home go={go} />}
      {route.name === "orchestrators" && <Orchestrators id={route.id ?? null} session={route.session ?? null} go={go} />}
      {route.name === "gary" && <GaryPage id={route.id ?? null} go={go} />}
      {route.name === "chat" && <Chat id={route.id} agent={route.agent} go={go} />}
      {route.name === "settings" && (
        <Settings onConnected={onConnected} expires={expires} section={route.section} />
      )}
      {route.name === "jobs" && <Jobs go={go} />}
      {route.name === "skills" && <Skills />}
      {route.name === "learning" && <Learning go={go} />}
      {route.name === "vault" && <Vault go={go} />}
      {route.name === "computer" && <Computer go={go} />}
      {route.name === "artifacts" && <Artifacts id={route.id ?? null} go={go} />}
      {route.name === "memory" && <MemoryScreen session={route.session ?? null} go={go} />}
      {route.name === "themes" && <Themes />}
    </Shell>
  );
}
