/**
 * Computer: Gary's own browser in a sandbox, live, at any time. Take it over with one button:
 * Gary's next step waits, your clicks and typing go to the box, and Gary is told only when you
 * had control, never what you typed. The action log shows every step with small before and
 * after pictures and the trust decision.
 */

import {
  useEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type CompositionEvent,
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent,
  type PointerEvent as PEvent,
} from "react";
import { askGary, type Ask } from "../components/Guard";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import type { ComputerInfo, ComputerStep } from "../lib/api";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary, type Route } from "../lib/context";
import { useCached } from "../lib/hooks";
import { ago } from "../lib/strings";
import { part } from "../lib/parts";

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

/** How far a finger may move before a tap counts as a swipe (CSS px). */
export const SWIPE = 10;

/** A swipe on the shown picture as a scroll on the computer's screen: the finger drags the page,
 * so moving up scrolls down, scaled from the picture to the real screen. */
export function swipeScroll(dy: number, shownHeight: number, height: number): number {
  return Math.round((-dy * height) / Math.max(1, shownHeight));
}

/** A tab of the computer's browser, as the frames and input answers list it. */
export type Tab = { id: string; url: string; title: string; active: boolean };

/** What the address bar opens: an address as it is (https:// added), words as a search. */
export function addressToUrl(text: string): string {
  const t = text.trim();
  if (!t) return "";
  if (/^[a-z][a-z0-9+.-]*:/i.test(t) && !/^[^/]+\.[a-z]{2,}:\d/i.test(t)) return t;
  if (!/\s/.test(t) && (/^[^/\s]+\.[a-z]{2,}(:\d+)?([/?#].*)?$/i.test(t) || /^localhost(:\d+)?/i.test(t))) return `https://${t}`;
  return `https://duckduckgo.com/?q=${encodeURIComponent(t)}`;
}

/** A tab's label: its title, else its address without the scheme. */
export function tabLabel(tab: Tab): string {
  if (tab.title && tab.title !== tab.url) return tab.title;
  if (!tab.url || tab.url === "about:blank") return "New tab";
  return tab.url.replace(/^https?:\/\//, "").replace(/\/$/, "");
}

/** The letter a tab shows in place of a site icon: the site's first, or a dot. */
export function tabInitial(tab: Tab): string {
  const host = /^https?:\/\/(?:www\.)?([^/:]+)/i.exec(tab.url)?.[1] ?? "";
  return host ? host[0].toUpperCase() : "·";
}

/** A key pressed while Gary's computer has the keyboard: the combo to send, or null when it is
 * text (that comes as input) or nothing the computer needs. */
export function keyCombo(e: { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean }): string | null {
  const named: Record<string, string> = {
    Enter: "enter", Tab: "tab", Backspace: "backspace", Delete: "delete", Escape: "escape",
    ArrowUp: "arrowup", ArrowDown: "arrowdown", ArrowLeft: "arrowleft", ArrowRight: "arrowright",
    Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown",
  };
  const mods = [e.ctrlKey && "ctrl", e.metaKey && "ctrl", e.altKey && "alt", e.shiftKey && "shift"].filter(Boolean) as string[];
  const unique = [...new Set(mods)];
  if (named[e.key]) return [...unique, named[e.key]].join("+");
  // a shortcut (select all, undo...): Cmd on a Mac is Ctrl on the Linux browser. Paste comes
  // as its own event with the text, so Ctrl+V is left to it.
  if ((e.ctrlKey || e.metaKey) && e.key.length === 1 && e.key.toLowerCase() !== "v") {
    return [...unique, e.key.toLowerCase()].join("+");
  }
  return null;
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
  const [tabs, setTabs] = useState<Tab[]>([]);
  const [fps, setFps] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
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
      if (Array.isArray(next.tabs)) setTabs(next.tabs as Tab[]);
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
  /** What Gary asks in his own card first, while a theme's stylesheet is worn (Guard.tsx). */
  const ASKS: Record<string, Ask> = {
    return: {
      title: "Give the browser back to Gary?",
      lines: [state?.url || "Gary's computer", "Gary carries on in these pages, signed in wherever you signed in."],
      yes: "Give it back",
    },
    reset: {
      title: "Reset Gary's computer?",
      lines: ["Its browser profile", "Every sign-in and cookie in it is wiped. It cannot be brought back."],
      yes: "Reset",
      danger: true,
    },
  };
  const act = async (action: string, body: Record<string, unknown> = {}) => {
    setBusy(true);
    setError(null);
    if (ASKS[action] && !(await askGary(ASKS[action]))) {
      setBusy(false);
      return;
    }
    return client
      .computerPost(action, body)
      .then((answer) => {
        if (action === "return") setOffer(answer.save_offer ?? null);
        refresh();
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false));
  };
  const [sending, setSending] = useState(0);
  // every input goes in order: a click, then the letters typed into what it focused
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const input = (body: Record<string, unknown>) => {
    setSending((n) => n + 1);
    setError(null);
    const next = queue.current.then(() =>
      client
        .computerPost<{ ok: boolean; tabs?: Tab[] }>("input", body)
        .then((answer) => {
          if (Array.isArray(answer.tabs) && answer.tabs.length) setTabs(answer.tabs);
        })
        .catch((e: Error) => setError(e.message))
        .finally(() => setSending((n) => n - 1)),
    );
    queue.current = next;
    return next;
  };
  // letters typed straight in gather for a moment and go as one text
  const pending = useRef("");
  const flushTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const flush = () => {
    if (flushTimer.current) clearTimeout(flushTimer.current);
    flushTimer.current = null;
    const text = pending.current;
    pending.current = "";
    if (text) void input({ kind: "type", text });
  };
  const typeText = (text: string) => {
    if (!text) return;
    pending.current += text;
    if (flushTimer.current) clearTimeout(flushTimer.current);
    flushTimer.current = setTimeout(flush, 60);
  };
  const sendKey = (combo: string) => {
    flush();
    void input({ kind: "key", combo });
  };
  const live = !!state?.owner_control;
  const size = state?.size ?? [1280, 800];

  // a tap: where it landed (a ring that fades), or the note that the owner must take over first
  const [tap, setTap] = useState<{ x: number; y: number; n: number } | null>(null);
  const [needTakeover, setNeedTakeover] = useState(false);
  useEffect(() => {
    if (!needTakeover) return;
    const t = setTimeout(() => setNeedTakeover(false), 3500);
    return () => clearTimeout(t);
  }, [needTakeover]);
  useEffect(() => {
    if (live) setNeedTakeover(false);
  }, [live]);

  // the wheel: deltas gather while one scroll is on its way, then go as one
  const wheel = useRef({ dy: 0, x: 0, y: 0, busy: false });
  const sendWheel = useRef<() => void>(() => undefined);
  sendWheel.current = () => {
    const w = wheel.current;
    if (w.busy || !w.dy) return;
    const dy = Math.max(-2400, Math.min(2400, w.dy));
    w.dy = 0;
    w.busy = true;
    void client
      .computerPost<{ ok: boolean }>("input", { kind: "scroll", dy, x: w.x, y: w.y })
      .catch((e: Error) => setError(e.message))
      .finally(() => {
        w.busy = false;
        sendWheel.current();
      });
  };
  const liveRef = useRef(live);
  liveRef.current = live;
  const sizeRef = useRef(size);
  sizeRef.current = size;
  useEffect(() => {
    const el = img.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!liveRef.current) return;
      e.preventDefault(); // the page under it stays put
      const box = el.getBoundingClientRect();
      const [x, y] = toScreen(e.clientX - box.left, e.clientY - box.top, box, sizeRef.current);
      const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? sizeRef.current[1] : 1;
      const w = wheel.current;
      w.dy += e.deltaY * unit;
      w.x = x;
      w.y = y;
      sendWheel.current();
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [frame !== null]);

  // a press on the picture: a tap clicks there, a finger's swipe scrolls
  const press = useRef<{ x: number; y: number; id: number; kind: string } | null>(null);
  const onDown = (e: PEvent<HTMLImageElement>) => {
    if (e.button !== 0) return;
    press.current = { x: e.clientX, y: e.clientY, id: e.pointerId, kind: e.pointerType };
    // the press would move the focus off the keyboard box (a tap's mousedown comes after)
    if (live) e.preventDefault();
    if (live && e.pointerType !== "mouse") e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onUp = (e: PEvent<HTMLImageElement>) => {
    const start = press.current;
    press.current = null;
    if (!start || start.id !== e.pointerId || !img.current) return;
    if (!live) {
      if (state?.running) setNeedTakeover(true);
      return;
    }
    const box = img.current.getBoundingClientRect();
    const moved = Math.hypot(e.clientX - start.x, e.clientY - start.y);
    if (moved > SWIPE) {
      if (start.kind === "mouse") return; // a mouse drag is not a click
      const [x, y] = toScreen(start.x - box.left, start.y - box.top, box, size);
      void input({ kind: "scroll", dy: swipeScroll(e.clientY - start.y, box.height, size[1]), x, y });
      return;
    }
    const [x, y] = toScreen(e.clientX - box.left, e.clientY - box.top, box, size);
    setTap({ x: e.clientX - box.left, y: e.clientY - box.top, n: Date.now() });
    flush();
    void input({ kind: "click", x, y });
    // the keyboard follows the click: at once with a mouse, on a phone once its keyboard is open
    if (start.kind === "mouse" || keysOn) keys.current?.focus({ preventScroll: true });
  };

  // the keyboard: a hidden box that has the focus while the owner types into the computer.
  // Named keys and shortcuts go as keys; text (also a phone keyboard's, and pastes) as text.
  const keys = useRef<HTMLTextAreaElement>(null);
  const [keysOn, setKeysOn] = useState(false);
  const composing = useRef(false);
  useEffect(() => {
    if (!live) keys.current?.blur();
  }, [live]);
  const keyHandlers = {
    onFocus: () => setKeysOn(true),
    onBlur: () => {
      flush();
      setKeysOn(false);
    },
    onKeyDown: (e: KeyboardEvent<HTMLTextAreaElement>) => {
      e.stopPropagation(); // the app's own shortcuts stay out of it
      if (!live || composing.current || e.nativeEvent.isComposing) return;
      const combo = keyCombo(e);
      if (combo === null) return;
      e.preventDefault();
      sendKey(combo);
    },
    onBeforeInput: (e: FormEvent<HTMLTextAreaElement>) => {
      const ev = e.nativeEvent as InputEvent;
      if (!live || composing.current) return;
      if (ev.inputType === "insertText" || ev.inputType === "insertReplacementText") {
        e.preventDefault();
        typeText(ev.data ?? "");
      } else if (ev.inputType === "insertLineBreak" || ev.inputType === "insertParagraph") {
        e.preventDefault();
        sendKey("enter");
      } else if (ev.inputType === "deleteContentBackward") {
        e.preventDefault();
        sendKey("backspace");
      }
    },
    onInput: (e: FormEvent<HTMLTextAreaElement>) => {
      // what a keyboard put in anyway (one that ignores the above) goes as text
      const el = e.currentTarget;
      if (composing.current || !el.value) return;
      if (live) typeText(el.value);
      el.value = "";
    },
    onCompositionStart: () => (composing.current = true),
    onCompositionEnd: (e: CompositionEvent<HTMLTextAreaElement>) => {
      composing.current = false;
      if (live) typeText(e.data);
      e.currentTarget.value = "";
    },
    onPaste: (e: ClipboardEvent<HTMLTextAreaElement>) => {
      e.preventDefault();
      if (live) typeText(e.clipboardData.getData("text/plain"));
    },
  };

  // the address bar: what the shown tab has open, and where the owner wants to go
  const [address, setAddress] = useState<string | null>(null);
  const shownUrl = frame?.url || state?.url || "";
  const go_ = (e: FormEvent) => {
    e.preventDefault();
    const url = addressToUrl(address ?? "");
    setAddress(null);
    (document.activeElement as HTMLElement | null)?.blur();
    if (url) void input({ kind: "open", url });
  };
  const nav = (go: string) => {
    if (!live) {
      if (state?.running) setNeedTakeover(true);
      return;
    }
    void input({ kind: "history", go });
  };
  const tab = (action: string, extra: Record<string, unknown> = {}) => {
    if (!live) {
      if (state?.running) setNeedTakeover(true);
      return;
    }
    void input({ kind: "tab", action, ...extra });
  };

  let body;
  if (!state) {
    body = <section {...part("card")} className="glass vpanel">{info.error ? <p className="fine err">{info.error.message}</p> : <Spinner />}</section>;
  } else if (!state.enabled) {
    body = (
      <section {...part("card")} className="glass vpanel vsetup" data-testid="computer-off">
        <div className="foff">
          <span>
            <b>Gary's computer is off.</b>{" "}
            {state.docker
              ? "Turn it on to let Gary use a browser of its own, in a sandbox."
              : "It needs Docker on the machine that runs gary serve, and Gary can't reach Docker."}
          </span>
          {state.docker && (
            <button
              {...part("button", "button-primary")} className="gen sm"
              onClick={() =>
                void askGary({
                  title: "Turn Gary's computer on?",
                  lines: ["A browser of Gary's own", "Gary can open web pages and use them in it, in a sandbox."],
                  yes: "Hold to turn it on",
                  hold: true,
                }).then((yes) => (yes ? client.changeConfig({ computer: { enabled: true } }).then(refresh) : undefined))
              }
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
      <div className="cgrid comp">
        <section {...part("card")} className="glass cview" data-testid="computer-view">
          {state.owner_control && (
            <div className="cbanner" data-testid="takeover-banner">
              <Icon name="computer" small />
              <span className="grow">
                <b>You have control.</b> Gary waits and doesn't see what you type.
              </span>
              <button {...part("button", "button-primary")} className="gen sm" onClick={() => void act("return")} disabled={busy} data-testid="return-to-gary">
                Return to Gary
              </button>
            </div>
          )}
          <div className="cbar">
            <span className={`chip ${state.running ? "ok" : "idle"}`}>{state.running ? "running" : "stopped"}</span>
            <span className="grow" />
            <span className="mono mut">{sending > 0 ? <Spinner /> : fps ? `${fps.toFixed(1)} fps` : ""}</span>
            {!state.running && (
              <button {...part("button")} className="ab sm" onClick={() => void act("start")} disabled={busy} data-testid="computer-start">
                Start
              </button>
            )}
            {state.running && !state.owner_control && (
              <button {...part("button", "button-primary")} className="gen sm" onClick={() => void act("takeover")} disabled={busy} data-testid="take-over">
                Take over
              </button>
            )}
            {state.running && (
              <button {...part("button")} className="ab sm" onClick={() => void act("stop")} disabled={busy}>
                Stop
              </button>
            )}
          </div>
          <div className={`cscreen${live ? " live" : ""}${keysOn && live ? " keys" : ""}`}>
            <div className="cwin" style={{ ["--ar" as string]: String(size[0] / size[1]) } as CSSProperties}>
              {state.running && (
                <div className="cchrome">
                  <div className="ctabs" role="tablist" data-testid="computer-tabs">
                    {tabs.map((t) => (
                      <div key={t.id} className={`ctab${t.active ? " on" : ""}`} role="tab" aria-selected={t.active} title={t.url}>
                        <button className="ctab-l" onClick={() => !t.active && tab("switch", { tab: t.id })}>
                          <span className="ctab-ic" aria-hidden>
                            {tabInitial(t)}
                          </span>
                          <span className="ctab-t">{tabLabel(t)}</span>
                        </button>
                        <button className="ctab-x" aria-label={`Close ${tabLabel(t)}`} onClick={() => tab("close", { tab: t.id })}>
                          <Icon name="x" small />
                        </button>
                      </div>
                    ))}
                    <button className="ctab-new" aria-label="New tab" onClick={() => tab("new")} data-testid="computer-new-tab">
                      +
                    </button>
                  </div>
                  <div className="ctool">
                    <button className="cnav" aria-label="Back" onClick={() => nav("back")}>
                      ←
                    </button>
                    <button className="cnav" aria-label="Forward" onClick={() => nav("forward")}>
                      →
                    </button>
                    <button className="cnav" aria-label="Reload" onClick={() => nav("reload")}>
                      ↻
                    </button>
                    <form className="caddr" onSubmit={go_}>
                      <input
                        value={address ?? shownUrl.replace(/^https:\/\//, "")}
                        readOnly={!live}
                        spellCheck={false}
                        autoCapitalize="off"
                        autoCorrect="off"
                        enterKeyHint="go"
                        aria-label="Address"
                        placeholder="Search or type an address"
                        onFocus={(e) => {
                          if (!live) return setNeedTakeover(true);
                          setAddress(shownUrl);
                          const el = e.currentTarget;
                          requestAnimationFrame(() => el.select());
                        }}
                        onChange={(e) => setAddress(e.target.value)}
                        onBlur={() => setAddress(null)}
                        onKeyDown={(e) => {
                          e.stopPropagation();
                          if (e.key === "Escape") e.currentTarget.blur();
                        }}
                        data-testid="computer-address"
                      />
                    </form>
                  </div>
                </div>
              )}
              {frame ? (
                <div className="cpic">
                  <img
                    ref={img}
                    src={`data:image/jpeg;base64,${frame.data}`}
                    alt="Gary's computer, live"
                    data-testid="computer-frame"
                    draggable={false}
                    onPointerDown={onDown}
                    onPointerUp={onUp}
                    onPointerCancel={() => (press.current = null)}
                    onContextMenu={(e) => live && e.preventDefault()}
                  />
                  <textarea
                    ref={keys}
                    className="ckeys"
                    aria-label="Type into Gary's computer"
                    autoCapitalize="off"
                    autoCorrect="off"
                    autoComplete="off"
                    spellCheck={false}
                    tabIndex={-1}
                    data-testid="computer-keys"
                    {...keyHandlers}
                  />
                  {tap && <span key={tap.n} className="ctap" style={{ left: tap.x, top: tap.y }} />}
                  {needTakeover && (
                    <div className="chint" data-testid="takeover-hint">
                      <span>Gary is driving. Take over to click, type and scroll yourself.</span>
                      <button {...part("button", "button-primary")} className="gen sm" onClick={() => void act("takeover")} disabled={busy}>
                        Take over
                      </button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="cpanel-empty">{state.running ? <Spinner /> : "Not running. Gary starts it when it needs it."}</div>
              )}
            </div>
          </div>
          {live && (
            <div className="ctype">
              <button
                type="button"
                className={`ab sm${keysOn ? " on" : ""}`}
                onPointerDown={(e) => e.preventDefault()}
                onClick={() => (keysOn ? keys.current?.blur() : keys.current?.focus({ preventScroll: true }))}
                data-testid="computer-keyboard"
              >
                <Icon name="keyboard" small /> {keysOn ? "Typing into Gary's computer" : "Keyboard"}
              </button>
              <span className="grow" />
              {["Tab", "Esc"].map((k) => (
                <button
                  key={k}
                  type="button"
                  {...part("button")} className="ab sm"
                  onPointerDown={(e) => e.preventDefault()}
                  onClick={() => sendKey(k === "Esc" ? "escape" : "tab")}
                >
                  {k}
                </button>
              ))}
              <button type="button" {...part("button")} className="ab sm" aria-label="Scroll up" onClick={() => void input({ kind: "scroll", dy: -500 })}>
                ↑
              </button>
              <button type="button" {...part("button")} className="ab sm" aria-label="Scroll down" onClick={() => void input({ kind: "scroll", dy: 500 })}>
                ↓
              </button>
            </div>
          )}
          {offer && (
            <div className="vbar" data-testid="save-login-offer">
              <span className="fine">
                Save the login you typed for <span className="mono">{offer.origin}</span> to the Vault?
              </span>
              <button
                {...part("button", "button-primary")} className="gen sm"
                data-testid="save-login"
                onClick={() =>
                  void askGary({
                    title: "Save this login to the Vault?",
                    lines: [offer.origin, "Gary can then sign in there with it, on his own."],
                    yes: "Hold to save it",
                    hold: true,
                  }).then((yes) =>
                    yes
                      ? client
                          .computerPost("save-login", {})
                          .then(() => setOffer(null))
                          .catch((e: Error) => setError(e.message))
                      : undefined,
                  )
                }
              >
                Save login to Vault
              </button>
              <button {...part("button")} className="ab sm" onClick={() => setOffer(null)}>
                No
              </button>
            </div>
          )}
          {error && <p className="fine err">{error}</p>}
        </section>
        <aside {...part("card")} className="glass clog" data-testid="computer-log">
          <h3>Action log</h3>
          {log.data && log.data.steps.length === 0 && <p className="fine">No steps yet.</p>}
          {log.data?.steps.map((step) => (
            <StepRow key={step.id} step={step} openSession={(id) => go({ name: "chat", id })} />
          ))}
          <div className="clog-foot">
            {!confirmReset ? (
              <button {...part("button", "button-danger")} className="ab sm danger" onClick={() => setConfirmReset(true)} data-testid="computer-reset">
                Reset computer
              </button>
            ) : (
              <span className="vconfirm">
                Wipe its browser profile (sign-ins, cookies)?
                <button {...part("button", "button-danger")} className="ab sm danger" onClick={() => void act("reset").then(() => setConfirmReset(false))}>
                  Reset
                </button>
                <button {...part("button")} className="ab sm" onClick={() => setConfirmReset(false)}>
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
