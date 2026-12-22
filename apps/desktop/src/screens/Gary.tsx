/** Gary's own page on a Gary with one orchestrator (API 38 and 39): his standing chat or one of his
 * sessions in the middle, and his sessions on the right. It is the Chat screen with another head
 * and another side panel. From API 40 an old link here goes on to the orchestrator it means. */

import { useEffect, useState } from "react";
import { TopBar } from "../components/Shell";
import { ApiError, GARY_PAGE_API, ORCHESTRATORS_API } from "../lib/api";
import { openSettings, routeHash, routeOf, useGary, type Route } from "../lib/context";
import { useMade } from "../lib/made";
import { part } from "../lib/parts";
import { Chat } from "./Chat";

export function GaryPage({ id, go }: { id: string | null; go: (r: Route) => void }) {
  const { client, health, version } = useGary();
  const api = health.api ?? 1;
  const known = useMade(client, api, 0, version).main?.id ?? null;
  const [asked, setAsked] = useState<string | null>(null);
  const [why, setWhy] = useState<string | null>(null);
  // it is made when it is first needed (after it was deleted, say)
  useEffect(() => {
    if (known || api < GARY_PAGE_API || api >= ORCHESTRATORS_API) return;
    let gone = false;
    client.orchestrator().then(
      (session) => !gone && setAsked(session.id),
      (error) => {
        if (gone) return;
        const hidden = error instanceof ApiError && error.status === 409;
        setWhy(hidden ? "This page is hidden. Turn it on in Settings, under General." : (error as Error).message);
      },
    );
    return () => {
      gone = true;
    };
  }, [client, api, known]);

  useEffect(() => {
    if (api < ORCHESTRATORS_API) return;
    const to = (route: Route) => window.location.replace(routeHash(route));
    if (!id) return to({ name: "orchestrators" });
    let gone = false;
    client.session(id).then(
      (session) => !gone && to(routeOf(session)),
      () => !gone && to({ name: "orchestrators" }),
    );
    return () => {
      gone = true;
    };
  }, [client, api, id]);
  if (api >= ORCHESTRATORS_API) return <TopBar crumbs={<b>Orchestrators</b>} />;

  const main = known ?? asked;
  if (main) return <Chat id={id ?? main} page={{ main }} go={go} />;
  const text = api < GARY_PAGE_API ? "This page needs a newer Gary. Update the one this app talks to." : why;
  return (
    <>
      <TopBar crumbs={<b>Gary</b>} />
      {text && (
        <div className="err-line" role="alert" data-testid="gary-hidden">
          <span className="grow">{text}</span>
          <button {...part("button")} className="ab" onClick={() => openSettings(go, "general")}>
            Open Settings
          </button>
        </div>
      )}
    </>
  );
}
