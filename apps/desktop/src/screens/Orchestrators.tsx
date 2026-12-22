/** Orchestrators (docs/design/orchestrator.md, API 40): the list of them on the left, one's
 * conversation or one of its sessions in the middle, its sessions on the right. The middle and the
 * right are the Chat screen's. */

import { useEffect, useState } from "react";
import {
  DeleteOrchestrator,
  NewOrchestrator,
  OrchestratorPane,
  OrchestratorSettings,
  type OrchestratorAsk,
} from "../components/Orchestrators";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import { ORCHESTRATORS_API } from "../lib/api";
import { openSettings, routeHash, useGary, type Route } from "../lib/context";
import { lastOrchestrator, rememberOrchestrator, useOrchestrators } from "../lib/orchestrators";
import { part } from "../lib/parts";
import { Chat } from "./Chat";

export function Orchestrators({ id, session, go }: { id: string | null; session: string | null; go: (r: Route) => void }) {
  const { client, health, version } = useGary();
  const api = health.api ?? 1;
  const state = useOrchestrators(client, api, 5_000, version);
  const [ask, setAsk] = useState<OrchestratorAsk | null>(null);
  const all = [...state.list, ...state.archived];
  const known = all.find((one) => one.id === id) ?? null;
  // without a name, the one opened last; its address says which, without a step in the history
  const start = id === null ? lastOrchestrator(state.list) : null;
  useEffect(() => {
    if (start) window.location.replace(routeHash({ name: "orchestrators", id: start.id }));
  }, [start?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = known && !known.archived ? known.id : null;
  useEffect(() => {
    if (shown) rememberOrchestrator(shown);
  }, [shown]);
  // an older Gary has the one page
  const old = api < ORCHESTRATORS_API;
  useEffect(() => {
    if (old) window.location.replace(routeHash({ name: "gary" }));
  }, [old]);

  const open = (to: string | null) => go({ name: "orchestrators", id: to });
  const about = ask && ask.kind !== "new" ? all.find((one) => one.id === ask.id) : undefined;
  const dialogs = (
    <>
      {ask?.kind === "new" && (
        <NewOrchestrator
          onClose={() => setAsk(null)}
          onMade={(one) => {
            setAsk(null);
            open(one.id);
          }}
        />
      )}
      {ask?.kind === "settings" && about && <OrchestratorSettings key={about.id} one={about} onClose={() => setAsk(null)} ask={setAsk} />}
      {ask?.kind === "delete" && about && (
        <DeleteOrchestrator
          one={about}
          onClose={() => setAsk(null)}
          onDeleted={() => {
            setAsk(null);
            if (about.id === id) open(null);
          }}
        />
      )}
    </>
  );
  /** `picked`: one was opened, also the one already on screen (a phone's list shuts). */
  const pane = (picked?: () => void) => (
    <OrchestratorPane
      state={state}
      current={id}
      open={(to) => {
        picked?.();
        open(to);
      }}
      ask={setAsk}
    />
  );

  if (known)
    return (
      <>
        <Chat
          id={session ?? known.id}
          page={{ main: known.id, one: known, list: pane, settings: () => setAsk({ kind: "settings", id: known.id }) }}
          go={go}
        />
        {dialogs}
      </>
    );

  const create = (
    <button className="gen" onClick={() => setAsk({ kind: "new" })} data-testid="first-orchestrator" {...part("button", "button-primary")}>
      <Icon name="plus" small />
      New orchestrator
    </button>
  );
  return (
    <>
      <TopBar crumbs={<b>Orchestrators</b>} />
      {state.off ? (
        !old && (
          <div className="err-line" role="alert" data-testid="orchestrators-off">
            <span className="grow">Orchestrators are off. Turn them on in Settings, under General.</span>
            <button {...part("button")} className="ab" onClick={() => openSettings(go, "general")}>
              Open Settings
            </button>
          </div>
        )
      ) : !state.loaded ? (
        state.error ? (
          <div className="err-line" role="alert">
            <span className="grow">{state.error}</span>
          </div>
        ) : (
          <div className="empty-chat" role="status" aria-label="Loading">
            <Spinner />
          </div>
        )
      ) : (
        <div className={`ogrid${state.archived.length || state.list.length ? " listed" : ""}`}>
          {(state.archived.length > 0 || state.list.length > 0) && pane()}
          <div className="empty-chat oempty" data-testid={id ? "orchestrator-gone" : "orchestrators-empty"}>
            {id ? (
              <>
                <h2>Not here any more</h2>
                <p>This orchestrator was deleted.</p>
              </>
            ) : (
              <>
                <Icon name="lead" />
                <h2>One for each project</h2>
                <p>
                  An orchestrator is one standing conversation about a project: you say what you want done, and it hands
                  the work to sessions of its own. It keeps track of them and tells you when something is finished or
                  needs you.
                </p>
              </>
            )}
            {create}
          </div>
        </div>
      )}
      {dialogs}
    </>
  );
}
