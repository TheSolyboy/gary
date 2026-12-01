/**
 * Computer: Gary's own browser in a sandbox, live, at any time. Take it over with one button:
 * Gary's next step waits, your clicks and typing go to the box, and Gary is told only when you
 * had control, never what you typed. The action log shows every step with small before and
 * after pictures and the trust decision.
 */

import { useEffect, useRef, useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import type { ComputerInfo, ComputerStep } from "../lib/api";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary, type Route } from "../lib/context";
import { useCached } from "../lib/hooks";
import { ago } from "../lib/strings";

/** Where a click on the shown picture lands on the computer's own screen. */
export function toScreen(
  x: number,
  y: number,
  shown: { width: number; height: number },
  size: [number, number],
): [number, number] {
  const sx = size[0] / Math.max(1, shown.width);
  const sy = size[1] / Math.max(1, shown.height);
  return [Math.round(x * sx), Math.round(y * sy)];
}

/** One line for a step in the log. */
export function stepText(step: ComputerStep): string {
  const a = step.action as Record<string, unknown>;
  const target = (a.target ?? {}) as Record<string, unknown>;
  const what = String(a.action ?? "step");
  if (what === "open") return `open ${String(a.url ?? "")}`;
  if (what === "fill_login" || what === "fill_card") return `${what.replace("_", " ")} from '${String(a.item ?? "")}'`;
  if (what === "type") return `type ${String(a.chars ?? "")} characters`;
  return `${what} ${String(target.name || target.tag || "")}`.trim();
}

export function Computer({ go }: { go: (route: Route) => void }) {
  const { client } = useGary();
  const [kick, setKick] = useState(0);
  const info = useCached(cacheKey(client, "computer"), () => client.computer(), [client, kick], 5_000, {
    persist: true,
  });
  const log = useCached(cacheKey(client, "computer-log"), () => client.computerLog(), [client, kick], 5_000);
  const [frame, setFrame] = useState<{ data: string; url: string } | null>(null);
  const [fps, setFps] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const [offer, setOffer] = useState<ComputerInfo["save_offer"]>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const img = useRef<HTMLImageElement>(null);
  const state = info.data;

  useEffect(() => {
    if (!state?.enabled) return;
    const times: number[] = [];
    const stop = client.computerFrames((next) => {
      if (next.type !== "frame" || !next.data) return;
      setFrame({ data: String(next.data), url: String(next.url ?? "") });
      const now = performance.now();
      times.push(now);
      while (times.length && now - times[0] > 3000) times.shift();
      setFps(times.length / 3);
    }, 4);
    return stop;
  }, [client, state?.enabled, state?.running]);

  const refresh = () => {
    invalidate(cacheKey(client, "computer"));
    invalidate(cacheKey(client, "computer-log"));
    setKick((k) => k + 1);
  };
  const act = (action: string, body: Record<string, unknown> = {}) => {
    setBusy(true);
    setError(null);
    return client
      .computerPost(action, body)
      .then((answer) => {
        if (action === "return") setOffer(answer.save_offer ?? null);
        refresh();
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false));
  };
  const input = (body: Record<string, unknown>) =>
    client.computerPost<{ ok: boolean }>("input", body).catch((e: Error) => setError(e.message));

  let body;
  if (!state) {
    body = <section className="glass vpanel">{info.error ? <p className="fine err">{info.error.message}</p> : <Spinner />}</section>;
  } else if (!state.enabled) {
    body = (
      <section className="glass vpanel vsetup" data-testid="computer-off">
        <div className="foff">
          <span>
            <b>Gary's computer is off.</b>{" "}
            {state.docker
              ? "Turn it on to let Gary use a browser of its own, in a sandbox."
              : "It needs Docker on the machine that runs gary serve, and Gary can't reach Docker."}
          </span>
          {state.docker && (
            <button
              className="gen sm"
              onClick={() => void client.changeConfig({ computer: { enabled: true } }).then(refresh)}
              data-testid="computer-turn-on"
            >
              Turn it on
            </button>
          )}
        </div>
      </section>
    );
  } else {
    body = (
      <div className="cgrid">
        <section className="glass cview" data-testid="computer-view">
          {state.owner_control && (
            <div className="cbanner" data-testid="takeover-banner">
              <Icon name="computer" small />
              <span className="grow">
                <b>You have control.</b> Gary waits and doesn't see what you type.
              </span>
              <button className="gen sm" onClick={() => void act("return")} disabled={busy} data-testid="return-to-gary">
                Return to Gary
              </button>
            </div>
          )}
          <div className="cbar">
            <span className={`chip ${state.running ? "ok" : "idle"}`}>{state.running ? "running" : "stopped"}</span>
            <span className="mono mut cu">{frame?.url || state.url || "about:blank"}</span>
            <span className="mono mut">{fps ? `${fps.toFixed(1)} fps` : ""}</span>
            {!state.running && (
              <button className="ab sm" onClick={() => void act("start")} disabled={busy} data-testid="computer-start">
                Start
              </button>
            )}
            {state.running && !state.owner_control && (
              <button className="gen sm" onClick={() => void act("takeover")} disabled={busy} data-testid="take-over">
                Take over
              </button>
            )}
            {state.running && (
              <button className="ab sm" onClick={() => void act("stop")} disabled={busy}>
                Stop
              </button>
            )}
          </div>
          <div className={`cscreen${state.owner_control ? " live" : ""}`}>
            {frame ? (
              <img
                ref={img}
                src={`data:image/jpeg;base64,${frame.data}`}
                alt="Gary's computer, live"
                data-testid="computer-frame"
                onClick={(e) => {
                  if (!state.owner_control || !img.current) return;
                  const box = img.current.getBoundingClientRect();
                  const [x, y] = toScreen(e.clientX - box.left, e.clientY - box.top, box, state.size);
                  void input({ kind: "click", x, y });
                }}
              />
            ) : (
              <div className="cpanel-empty">{state.running ? <Spinner /> : "Not running. Gary starts it when it needs it."}</div>
            )}
          </div>
          {state.owner_control && (
            <form
              className="ctype"
              onSubmit={(e) => {
                e.preventDefault();
                if (typed) void input({ kind: "type", text: typed });
                setTyped("");
              }}
            >
              <input
                value={typed}
                type="password"
                placeholder="Type into the box you clicked"
                aria-label="Type into Gary's computer"
                onChange={(e) => setTyped(e.target.value)}
                data-testid="computer-type"
              />
              <button className="ab sm" type="submit">
                Type
              </button>
              {["Enter", "Tab", "Backspace"].map((k) => (
                <button key={k} type="button" className="ab sm" onClick={() => void input({ kind: "key", combo: k.toLowerCase() })}>
                  {k}
                </button>
              ))}
              <button type="button" className="ab sm" onClick={() => void input({ kind: "scroll", dy: 400 })}>
                Scroll
              </button>
            </form>
          )}
          {offer && (
            <div className="vbar" data-testid="save-login-offer">
              <span className="fine">
                Save the login you typed for <span className="mono">{offer.origin}</span> to the Vault?
              </span>
              <button
                className="gen sm"
                onClick={() =>
                  void client
                    .computerPost("save-login", {})
                    .then(() => setOffer(null))
                    .catch((e: Error) => setError(e.message))
                }
              >
                Save login to Vault
              </button>
              <button className="ab sm" onClick={() => setOffer(null)}>
                No
              </button>
            </div>
          )}
          {error && <p className="fine err">{error}</p>}
        </section>
        <aside className="glass clog" data-testid="computer-log">
          <h3>Action log</h3>
          {log.data && log.data.steps.length === 0 && <p className="fine">No steps yet.</p>}
          {log.data?.steps.map((step) => (
            <StepRow key={step.id} step={step} openSession={(id) => go({ name: "chat", id })} />
          ))}
          <div className="clog-foot">
            {!confirmReset ? (
              <button className="ab sm danger" onClick={() => setConfirmReset(true)} data-testid="computer-reset">
                Reset computer
              </button>
            ) : (
              <span className="vconfirm">
                Wipe its browser profile (sign-ins, cookies)?
                <button className="ab sm danger" onClick={() => void act("reset").then(() => setConfirmReset(false))}>
                  Reset
                </button>
                <button className="ab sm" onClick={() => setConfirmReset(false)}>
                  Keep
                </button>
              </span>
            )}
          </div>
        </aside>
      </div>
    );
  }
  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Computer</b>
            {state?.enabled && <span className="mut mono">{state.size.join("x")}</span>}
          </>
        }
      />
      {body}
    </>
  );
}

function StepRow({ step, openSession }: { step: ComputerStep; openSession: (id: string) => void }) {
  const { client } = useGary();
  const [pics, setPics] = useState<{ before?: string; after?: string }>({});
  useEffect(() => {
    let live = true;
    const urls: string[] = [];
    for (const which of ["before", "after"] as const) {
      if (!step[which]) continue;
      void client
        .computerPicture(step.id, which)
        .then((blob) => {
          const url = URL.createObjectURL(blob);
          urls.push(url);
          if (live) setPics((old) => ({ ...old, [which]: url }));
        })
        .catch(() => undefined);
    }
    return () => {
      live = false;
      urls.forEach((u) => URL.revokeObjectURL(u));
    };
  }, [client, step]);
  const tone = step.decision.startsWith("refused") ? "err" : step.decision === "free" ? "idle" : "ok";
  return (
    <div className="cstep" data-testid="computer-step">
      <div className="cstep-h">
        <span className={`chip ${tone}`}>{step.decision}</span>
        <span className="cstep-t">{stepText(step)}</span>
        <span className="mono mut">{ago(step.ts)}</span>
      </div>
      {(pics.before || pics.after) && (
        <div className="cstep-p">
          {pics.before && <img src={pics.before} alt="before" />}
          {pics.after && <img src={pics.after} alt="after" />}
        </div>
      )}
      {step.session_id && (
        <button className="lnk fine" onClick={() => openSession(step.session_id!)}>
          its chat
        </button>
      )}
    </div>
  );
}
