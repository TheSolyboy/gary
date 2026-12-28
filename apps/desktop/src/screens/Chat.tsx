/** Chat: one session, streaming over SSE, with tool rows, approvals, interrupt and compaction. */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Icon, Spinner } from "../components/Icons";
import { AgentPicker, EffortPicker, ModelPicker } from "../components/Pickers";
import { SessionPlan } from "../components/PlanUsage";
import { RENAMED_EVENT, SessionPane } from "../components/SessionPane";
import { TopBar } from "../components/Shell";
import {
  ContextCard,
  GaryBlock,
  LiveAlone,
  LiveQuiff,
  ProcessesCard,
  SessionCard,
  ToolsCard,
  TurnQuiff,
  UserBubble,
  groupBlocks,
  useTurnQuiff,
  type TurnQuiffState,
} from "../components/Transcript";
import { QuiffFlight, type Flight } from "../components/QuiffFlight";
import { AttachButtons, PendingFiles, usePendingFiles } from "../components/Attachments";
import { MessageInput } from "../components/MessageInput";
import { VoicePanel } from "../components/VoicePanel";
import { firstApproval, whoTalks, workingChildren } from "../lib/voiceWho";
import { GuardDock, waitingIn } from "../components/Guard";
import { useLook } from "../lib/look";
import type { SlashRow } from "../lib/compose";
import { textFlight } from "../lib/textFlight";
import { MemoryFlowCard, MemoryFlowLayer, useMemoryFlow } from "../components/MemoryFlow";
import {
  AGENTIC_API,
  ApiError,
  ATTACH_API,
  DELEGATE_BG_API,
  ORCHESTRATORS_API,
  type AttachmentRef,
  type MemoryState,
  type NextStep,
  type Orchestrator,
  type ConfigState,
  type ProcessInfo,
  type SessionDetail,
  type VoiceSettings,
  type VoiceUsage,
  type WireEvent,
  VOICE_API,
  VOICE_THREE_API,
  VOICE_USAGE_API,
} from "../lib/api";
import { agentOf, useAgents } from "../lib/agents";
import { setMemoryBank } from "../lib/memoryBank";
import { draftKey, loadDraft, saveDraft } from "../lib/drafts";
import { drawnBlocks, useChatWindow } from "../lib/chatWindow";
import { handOff, openSettings, rememberChat, routeHash, routeOf, takeHandoff, useGary, type Handoff, type Route } from "../lib/context";
import { followTurn } from "../lib/follow";
import { ArtifactViewer } from "../components/Artifact";
import { ARTIFACTS_KEY, clampShare, shareAt } from "../lib/artifacts";
import { cacheKey, invalidate, put } from "../lib/cache";
import { usePref } from "../lib/prefs";
import { autoGrow, useCached, useDismiss, useMediaQuery } from "../lib/hooks";
import {
  VOICE_EVENT,
  takeVoiceRequest,
  useVoice,
  voice,
  voiceBlocked,
  voiceKey,
  type VoiceHost,
} from "../lib/voice";
import { QUIFF_LABEL, quiffBox, type QuiffSize } from "../lib/quiff";
import { feetOf, type FlightKind, type Point } from "../lib/quiffJump";
import { useBigMotion } from "../lib/motion";
import { useDrawerSwipe } from "../lib/swipe";
import { modelLabel, sessionTitle } from "../lib/strings";
import {
  answerApproval,
  answerLabel,
  answerModels,
  answerQuestion,
  giveSecret,
  applyEvent,
  approvalFailed,
  beforeRunningTurn,
  emptyTranscript,
  fromMessages,
  questionFailed,
  startTurn,
  type Transcript,
} from "../lib/transcript";
import { part } from "../lib/parts";
import { useInFront } from "../lib/front";
import { COMPACT_API, compactingAfter } from "../lib/threshold";
import { GaryMark } from "../components/GaryMark";
import { ArchivedStrip, GaryHead, MadePanel, MadeStrip } from "../components/Made";
import { madeEvent, useMade } from "../lib/made";

/** Gary's one page (below API 40) has no list to swipe in. */
const noList = () => undefined;

/** The chats this window asked the daemon to compact, whose answer has not come back. A set of
 * ids and not a flag of the screen: another chat is not being compacted because this one is. */
const asking = new Set<string>();

const SAVED_SECONDS = 6;
/** Chats on screen (voice mode ends when the last one closes). */
let chatsOpen = 0;

type Link = "ok" | "reconnecting" | "lost";

export function Chat({
  id,
  agent: startAgent,
  page,
  go,
}: {
  id: string | null;
  /** An orchestrator's page: `main` is its conversation, `id` that or one of its sessions, and its
   * sessions stand on the right. From API 40 `one` is the orchestrator, `list` draws all of them,
   * where the chats are otherwise, and `settings` opens its settings; before that it is Gary's one page,
   * with no list. */
  page?: { main: string; one?: Orchestrator; list?: (picked: () => void) => ReactNode; settings?: () => void };
  /** For a new chat: the agent it starts with (from Home's tiles or a link). */
  agent?: string;
  go: (r: Route) => void;
}) {
  const { client, status, touch, online, health, refreshStatus, version } = useGary();
  /** The orchestrator's own conversation, on its page. */
  const isMain = page !== undefined && id === page.main;
  /** API 40: this is one orchestrator of several. */
  const one = page?.one;
  const made = useMade(client, health.api ?? 1, page && !isMain ? 5_000 : 0, version, page?.main ?? null);
  // a theme's stylesheet is worn: what waits for an answer is drawn in the protected zone
  const { sheetOn } = useLook();
  const canAttach = (health.api ?? 1) >= ATTACH_API;
  const agents = useAgents(client, health.api ?? 1);
  const [draftAgent, setDraftAgent] = useState(startAgent ?? "gary");
  useEffect(() => {
    if (!id && startAgent) setDraftAgent(startAgent);
  }, [id, startAgent]);
  const [session, setSession] = useState<SessionDetail | null>(null);
  const [t, setT] = useState<Transcript>(emptyTranscript);
  const [problem, setProblem] = useState<string | null>(null);
  const [link, setLink] = useState<Link>("ok");
  const [text, setText] = useState("");
  const [draftModel, setDraftModel] = useState<string | null>(null);
  const [draftEffort, setDraftEffort] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  /** A phone: the session list over the chat, opened from the top bar or by a swipe. */
  const [listOpen, setListOpen] = useState(false);
  useEffect(() => setListOpen(false), [id, startAgent]);
  const [memory, setMemory] = useState<MemoryState | null>(null);
  /** The save in `memory` is news here (a turn ended in this window), not one already going when
   * the chat was opened: only news makes Quiff play his memory animation. */
  const [memoryNews, setMemoryNews] = useState(false);
  const [processes, setProcesses] = useState<ProcessInfo[]>([]);
  /** The daemon says this chat is being compacted, by whoever asked, also by the agent in the
   * middle of a turn (the session's `compacting`, and the watch stream's events). */
  const [compactingRemote, setCompactingRemote] = useState(false);
  /** A message from Home for a chat where a turn already runs (the orchestrator, when Gary started
   * one himself): it goes when that turn ends. */
  const [held, setHeld] = useState<{ id: string; message: Handoff } | null>(null);
  const [, askingChanged] = useState(0);
  const compacting = compactingRemote || (id !== null && asking.has(id));
  /** The chat on screen now, for what comes back after another one was opened. */
  const idNow = useRef(id);
  idNow.current = id;
  /** An orchestrator's page: which side of the panel shows, and in a narrow window whether it is open. */
  const [tab, setTab] = useState<"sessions" | "context">("sessions");
  const [sideOpen, setSideOpen] = useState(false);
  useEffect(() => setSideOpen(false), [id]);
  useEffect(() => {
    if (!sideOpen) return;
    const shut = (event: KeyboardEvent) => event.key === "Escape" && setSideOpen(false);
    window.addEventListener("keydown", shut);
    return () => window.removeEventListener("keydown", shut);
  }, [sideOpen]);
  /** A phone: the context card has no column of its own there, it opens from the top bar. */
  const narrow = useMediaQuery("(max-width: 760px)");
  const [contextOpen, setContextOpen] = useState(false);
  useEffect(() => setContextOpen(false), [id]);
  const contextButton = useRef<HTMLButtonElement>(null);
  const contextSheet = useDismiss(contextOpen, () => setContextOpen(false), contextButton);
  const configKey = cacheKey(client, "config");
  const config = useCached<ConfigState>(configKey, () => client.config(), [client], undefined, { persist: true });
  const compression = (health.api ?? 1) >= COMPACT_API ? (config.data?.compression ?? null) : null;
  const agentic = (health.api ?? 1) >= AGENTIC_API;
  /** The chat where a turn of the daemon's own started before this window was done with the last. */
  const missed = useRef<string | null>(null);
  const runningNow = useRef(false);
  runningNow.current = t.running;
  const follow = useRef<AbortController | null>(null);
  const feed = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const stick = useRef(true);
  /** How far up the chat is drawn. */
  const older = useChatWindow(t.items, feed, stick);
  const memoryTimer = useRef<number | undefined>(undefined);
  /** The memory flow's event handler, current on every render (`run` is made once per session). */
  const flowEvent = useRef<(event: WireEvent) => void>(() => {});
  /** The chat column: where the live Quiff is looked for when a message is sent. */
  const chatBox = useRef<HTMLElement>(null);
  /** The live Quiff's place in the transcript, where a flight lands. */
  const slot = useRef<HTMLSpanElement>(null);
  /** The session a new chat just made, whose first message is on its way: until it is drawn,
   * Quiff stays in the composer's agent picker, as in a new chat. */
  const newChat = useRef<string | null>(null);
  /** Quiff in flight from where it stood to under the new message. */
  const [flight, setFlight] = useState<Flight | null>(null);
  /** Set by a send, taken by the render that draws the new message: where the flight starts. */
  const takeOff = useRef<{ from: Point; fromSize: QuiffSize; composer: boolean; kind: FlightKind } | null>(null);
  const flightKey = useRef(0);
  // Quiff's jump to a new message is one of the big animations; without them it fades in there
  const jumping = useBigMotion();
  /** The artifact open in the panel beside the chat (its version; null: the newest). */
  const [panel, setPanel] = useState<{ id: string; version: number | null } | null>(null);
  const [savedShare, saveShare] = usePref("artifactShare");
  const [share, setShare] = useState(() => clampShare(savedShare));
  const grid = useRef<HTMLDivElement>(null);
  // a phone: swipe right on the chat to open the session list, left to shut it
  const hasList = !page || Boolean(page.list);
  useDrawerSwipe(grid, hasList && listOpen, hasList ? setListOpen : noList);
  /** The artifact tool made or changed one: show it at once, and let every list know. */
  const artifactMade = useCallback(
    (event: WireEvent) => {
      const made = event.artifact as { id?: unknown } | undefined;
      if (event.type !== "tool_finished" || !made || typeof made !== "object" || !made.id) return;
      invalidate(cacheKey(client, ARTIFACTS_KEY));
      setPanel({ id: String(made.id), version: null });
      void refreshStatus();
    },
    [client, refreshStatus],
  );

  const refreshSession = useCallback(async () => {
    if (!id) return;
    try {
      const fresh = await client.session(id);
      if (idNow.current === id) {
        setSession(fresh);
        setCompactingRemote(fresh.compacting === true);
      }
    } catch {
      /* the next turn or reload will try again */
    }
  }, [client, id]);

  // a rename in the session list shows in the open chat's title at once
  useEffect(() => {
    const renamed = (event: Event) => {
      const { id: renamedId, title } = (event as CustomEvent<{ id: string; title: string }>).detail;
      setSession((s) => (s && s.id === renamedId ? { ...s, title } : s));
    };
    window.addEventListener(RENAMED_EVENT, renamed);
    return () => window.removeEventListener(RENAMED_EVENT, renamed);
  }, []);

  /** The titles model named the session (session_title, in its turn or on its watch stream):
   * the open chat and the session lists show the new title at once, as after a rename. */
  const titled = useCallback(
    (sessionId: string, event: WireEvent) => {
      const title = typeof event.title === "string" ? event.title : "";
      if (!title) return;
      window.dispatchEvent(new CustomEvent(RENAMED_EVENT, { detail: { id: sessionId, title } }));
      invalidate(cacheKey(client, "sessions"));
      touch();
    },
    [client, touch],
  );

  const watchMemory = useCallback(
    (sessionId: string, news = true) => {
      window.clearTimeout(memoryTimer.current);
      setMemoryNews(news);
      const ask = async () => {
        try {
          const state = await client.memoryState(sessionId);
          setMemory(state);
          if (state.enabled && (state.saving ?? 0) > 0) {
            memoryTimer.current = window.setTimeout(ask, 1000);
          } else if (state.last === "saved" && (state.age ?? 99) < SAVED_SECONDS) {
            memoryTimer.current = window.setTimeout(ask, (SAVED_SECONDS - (state.age ?? 0)) * 1000 + 100);
          }
        } catch {
          setMemory(null);
        }
      };
      void ask();
    },
    [client],
  );

  /** `followElsewhere` below, for the code above it. */
  const followNow = useRef<() => Promise<void>>(async () => undefined);
  /** Read a turn's events until it ends, attaching again if the stream drops. */
  const run = useCallback(
    async (
      sessionId: string,
      open: (signal: AbortSignal) => AsyncIterable<WireEvent>,
      after = 0,
      joined = false,
    ) => {
      follow.current?.abort();
      const controller = new AbortController();
      follow.current = controller;
      const { signal } = controller;
      try {
        const end = await followTurn(
          open(signal),
          {
            attach: (from) => client.attach(sessionId, from, signal),
            onEvent: (event) => {
              setT((prev) => applyEvent(prev, event));
              // a turn joined while it runs (the chat opened again) replays its events: its
              // recall is over, and its dots must not fly again
              // and what happened before this window attached comes marked `replay`
              if (!event.replay && !(joined && event.type === "memory_recalled")) flowEvent.current(event);
              artifactMade(event);
              if (event.type === "session_title") titled(sessionId, event);
            },
            onReconnecting: () => setLink("reconnecting"),
            onReconnected: () => setLink("ok"),
            signal,
          },
          after,
        );
        if (end === "aborted") return;
        setLink(end === "lost" ? "lost" : "ok");
      } catch (error) {
        if (signal.aborted) return;
        setT((prev) =>
          applyEvent({ ...prev }, { type: "turn_error", seq: 0, message: (error as Error).message }),
        );
      }
      if (signal.aborted) return;
      setT((prev) => ({ ...prev, running: false }));
      touch();
      void refreshSession();
      if (missed.current === sessionId) {
        // the daemon went straight on with a turn of its own (what his sessions reported): that one
        missed.current = null;
        runningNow.current = false;
        void followNow.current();
      }
      watchMemory(sessionId);
    },
    [client, touch, refreshSession, watchMemory, artifactMade, titled],
  );

  /** Files picked, dropped or pasted: checked, then uploaded at once so sending is quick. */
  const pending = usePendingFiles(client, setProblem);
  const { files, uploading, ready } = pending;
  const addFiles = pending.add;
  const removeFile = pending.remove;
  const clearFiles = pending.clear;

  /** What is typed and not sent yet, kept per chat so leaving and coming back finds it. */
  const draft = draftKey(id, draftAgent);
  const draftNow = useRef(draft);
  draftNow.current = draft;
  const type = useCallback((value: string) => {
    setText(value);
    saveDraft(draftNow.current, value);
  }, []);
  useLayoutEffect(() => {
    setText(loadDraft(draft));
    // after the text is in, the box takes its height
    window.requestAnimationFrame(() => {
      if (box.current) autoGrow(box.current);
    });
  }, [draft]);

  // "/compress" in the box runs the same compaction as the button (set below, where it is)
  const compactNow = useRef<() => Promise<void>>(async () => {});
  const send = useCallback(
    async (raw: string, given?: AttachmentRef[], spoken = false, language = ""): Promise<boolean> => {
      const prompt = raw.trim();
      const attachments = given ?? ready;
      if (!prompt && !attachments.length) return false;
      if (!given && uploading) return false;
      // the app's own commands (the menu under "/" lists them); "/skill" goes to the daemon
      const command = given ? "" : prompt.toLowerCase();
      if (command === "/new") {
        type("");
        go({ name: "chat", id: null });
        return false;
      }
      if (command === "/compress" && id) {
        type("");
        void compactNow.current();
        return false;
      }
      if (!id) {
        try {
          const created = await client.createSession({
            ...(draftModel ? { model: draftModel } : {}),
            ...(draftEffort ? { effort: draftEffort } : {}),
            ...(draftAgent !== "gary" ? { agent: draftAgent } : {}),
          });
          handOff(created.id, { text: prompt, attachments, ...(spoken ? { voice: true, language } : {}) });
          newChat.current = created.id;
          if (!spoken) {
            textFlight(typedIn(box.current), prompt);
            type("");
            clearFiles();
          }
          touch();
          go({ name: "chat", id: created.id });
          return true;
        } catch (error) {
          setProblem((error as Error).message);
        }
        return false;
      }
      if (!given && !spoken) {
        // what was typed turns into pixels and flies up to the new message
        textFlight(typedIn(box.current), prompt);
        type("");
        clearFiles();
      }
      if (box.current) box.current.style.height = "auto";
      stick.current = true;
      takeOff.current = standing(chatBox.current, jumping);
      setT((prev) => startTurn(prev, prompt, attachments));
      touch();
      const ids = attachments.map((a) => a.id);
      void run(id, (signal) => client.turn(id, prompt, signal, ids, undefined, spoken, language));
      // The first message names the session; show the title while the turn runs.
      window.setTimeout(() => void refreshSession(), 800);
      return true;
    },
    [id, client, draftModel, draftEffort, draftAgent, go, run, touch, refreshSession, ready, uploading, jumping, type, clearFiles],
  );

  /** A next-step button under the last answer: the label is the owner's message in the chat,
   * the prompt (the daemon expands a quality gate) is what the model gets. */
  const sendStep = useCallback(
    (step: NextStep) => {
      if (!id || t.running) return;
      stick.current = true;
      takeOff.current = standing(chatBox.current, jumping);
      setT((prev) => startTurn(prev, step.label));
      touch();
      void run(id, (signal) => client.turn(id, step.prompt, signal, [], step));
    },
    [id, t.running, client, run, touch, jumping],
  );

  /** Bumped when the page comes back after a while away (a phone's browser in the background,
   * another app in front): the open session is read again, as if it had just been opened. A
   * phone's browser freezes the page while it is away and the turn's stream dies with it, so
   * without this the chat showed a dead "Gary did not answer" until another chat was opened. */
  const [resumed, setResumed] = useState(0);
  const opened = useRef<string | null>(null);
  useEffect(() => {
    let away = 0;
    const seen = () => {
      if (document.visibilityState === "hidden") {
        away = Date.now();
        return;
      }
      if (away && Date.now() - away > 2000) setResumed((n) => n + 1);
      away = 0;
    };
    const back = (event: PageTransitionEvent) => {
      if (event.persisted) setResumed((n) => n + 1);
    };
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pageshow", back);
    return () => {
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("pageshow", back);
    };
  }, []);
  // the daemon was away and answers again: the open chat catches up the same way
  const wasOnline = useRef(online);
  useEffect(() => {
    if (online && !wasOnline.current) setResumed((n) => n + 1);
    wasOnline.current = online;
  }, [online]);

  // Open a session: draw what is stored, and attach to its turn if one is running. Read again
  // on a resume, keeping what is on screen until the fresh copy is there.
  useEffect(() => {
    const again = id !== null && opened.current === id;
    opened.current = id;
    follow.current?.abort();
    window.clearTimeout(memoryTimer.current);
    setProblem(null);
    setLink("ok");
    if (!again) {
      setT(emptyTranscript());
      older.reset(); // the next chat may be here before the empty one is ever drawn
      setSession(null);
      setMemory(null);
      setProcesses([]);
      setCompactingRemote(false);
      stick.current = true;
      setFlight(null);
      takeOff.current = null;
      setPanel(null);
    }
    if (!id) return;
    let cancelled = false;
    (async () => {
      let detail: SessionDetail;
      try {
        detail = await client.session(id, true);
      } catch (error) {
        if (!cancelled) setProblem((error as Error).message);
        return;
      }
      if (cancelled) return;
      setSession(detail);
      setProcesses(detail.processes ?? []);
      setCompactingRemote(detail.compacting === true);
      const messages = detail.messages ?? [];
      const handed = again ? null : takeHandoff(id);
      if (detail.running) {
        setT({ ...fromMessages(beforeRunningTurn(messages), detail.children), running: true });
        void run(id, (signal) => client.attach(id, 0, signal), 0, true);
        watchMemory(id, false);
        if (handed) {
          setHeld({ id, message: handed });
          saveDraft(id, handed.text); // leaving before it went leaves it in the box
        }
      } else {
        setT(fromMessages(messages, detail.children));
        watchMemory(id, false);
        if (handed) void send(handed.text, handed.attachments ?? [], handed.voice, handed.language);
      }
    })();
    return () => {
      cancelled = true;
      follow.current?.abort();
    };
    // `send` and `run` change with the session; this effect is about opening it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, client, resumed]);

  /** A turn started without this window (a background process ended, or another app sent a
   * message): draw what is stored and follow the rest live. */
  const followElsewhere = useCallback(async () => {
    if (!id || runningNow.current) return;
    try {
      const detail = await client.session(id, true);
      if (runningNow.current) return;
      if (!detail.running) {
        // it ended before this window could follow it (a short delegate or notify turn): what
        // is stored has it all
        setSession(detail);
        setT(fromMessages(detail.messages ?? [], detail.children));
        return;
      }
      setSession(detail);
      setT({ ...fromMessages(beforeRunningTurn(detail.messages ?? []), detail.children), running: true });
      void run(id, (signal) => client.attach(id, 0, signal));
    } catch {
      /* the next event or reload tries again */
    }
  }, [client, id, run]);

  followNow.current = followElsewhere;
  // a turn of Gary's own in which he chose to say nothing: what is stored says so, draw that
  useEffect(() => {
    if (t.silent && !t.running) void followNow.current();
  }, [t.silent, t.running]);

  const sendNow = useRef(send);
  sendNow.current = send;
  // the turn that was in the way of a message from Home is over: send it, unless Gary has started
  // another one, which is then waited for too
  useEffect(() => {
    if (!held || t.running) return;
    if (held.id !== id) return setHeld(null);
    const timer = window.setTimeout(async () => {
      try {
        if ((await client.session(held.id)).running) return void followNow.current();
      } catch {
        /* the send below says what is wrong */
      }
      if (idNow.current !== held.id) return;
      const { text: typed, attachments, voice: spoken, language } = held.message;
      setHeld(null);
      if (loadDraft(held.id) === typed) saveDraft(held.id, "");
      void sendNow.current(typed, attachments ?? [], spoken, language);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [held, t.running, id, client]);

  const several = (health.api ?? 1) >= ORCHESTRATORS_API;
  // Watch the session while it is open: processes that start and end, and turns that start
  // elsewhere. Reconnects with a pause when the stream drops.
  useEffect(() => {
    if (!id || !agentic) return;
    const controller = new AbortController();
    (async () => {
      while (!controller.signal.aborted) {
        try {
          for await (const event of client.watch(id, controller.signal)) {
            if (controller.signal.aborted) break;
            setCompactingRemote((now) => compactingAfter(now, event));
            if (event.type === "compaction_ended") compactionEnded.current(id, event);
            madeEvent(client, event, several ? id : null); // an orchestrator's: its sessions, by state
            if (event.type === "hello" || event.type === "processes") {
              const items = (event.type === "hello" ? event.processes : event.items) as ProcessInfo[] | undefined;
              if (items) setProcesses(items);
            }
            // is it unread now? (the turn may have been too short for this window to follow)
            if (event.type === "turn_ended" && !runningNow.current) void refreshSession();
            if (event.type === "turn_started" && runningNow.current && event.source !== "user") missed.current = id;
            if (event.type === "turn_started" || (event.type === "hello" && event.running)) {
              void followElsewhere();
            }
            // a subagent working in the background while no turn runs here (API 36): its card
            if (event.type === "subagent_update" || event.type === "subagent_finished") {
              // the watch stream counts its own events: not the turn's sequence
              setT((prev) => applyEvent(prev, { ...event, seq: 0 }));
            }
            if (event.type === "memory_saved") flowEvent.current(event);
            if (event.type === "session_title") titled(id, event);
          }
        } catch {
          /* dropped; try again below */
        }
        await new Promise((resolve) => window.setTimeout(resolve, 2000));
      }
    })();
    return () => controller.abort();
  }, [client, id, agentic, several, followElsewhere, titled, refreshSession]);

  // Finished, not seen yet (docs/design/orchestrator.md): what ended here is seen while the chat
  // is on screen in the window in front, and otherwise when that window comes back to the front.
  const front = useInFront();
  const unseenHere = session?.id === id && session?.unread === true;
  useEffect(() => {
    if (!id || !front || !unseenHere) return;
    void client.seenSession(id).then(
      () => {
        setSession((s) => (s?.id === id ? { ...s, unread: false, unread_error: false } : s));
        invalidate(cacheKey(client, "sessions"));
      },
      () => undefined, // the next time it is read again
    );
  }, [client, id, front, unseenHere]);

  useEffect(() => () => window.clearTimeout(memoryTimer.current), []);
  const onPage = page !== undefined;
  // a link to an orchestrator's chat, or to one of its sessions (a push, a bookmark, a job's run):
  // they have a page of their own
  const place = !onPage && session && session.id === id ? routeOf(session) : null;
  const elsewhere = place && place.name !== "chat" ? routeHash(place) : null;
  const ordinary = place !== null && elsewhere === null;
  useEffect(() => {
    if (id && ordinary) rememberChat(id);
  }, [id, ordinary]);
  useEffect(() => {
    if (elsewhere) window.location.replace(elsewhere);
  }, [elsewhere]);
  // its model or effort was changed in its settings: the pickers here say so
  const ownModel = isMain && one ? `${one.model} ${one.effort ?? ""}` : null;
  useEffect(() => {
    if (ownModel !== null) void refreshSession();
  }, [ownModel, refreshSession]);

  // Keep the newest text in view unless the user scrolled up to read.
  useLayoutEffect(() => {
    const el = feed.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [t]);
  // ...also when the feed itself changes size or a picture in it loads late: on a phone the chat
  // is hidden under the session list while the next one is drawn, and comes back at its full
  // size afterwards; the keyboard takes and gives back height; a picture grows its message.
  // Without this the feed could stay scrolled to where the text no longer was: an empty chat.
  useEffect(() => {
    const el = feed.current;
    if (!el) return;
    const bottom = () => {
      if (stick.current) el.scrollTop = el.scrollHeight;
    };
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(bottom);
    watch?.observe(el);
    el.addEventListener("load", bottom, true);
    return () => {
      watch?.disconnect();
      el.removeEventListener("load", bottom, true);
    };
  }, []);

  const interrupt = useCallback(async () => {
    if (!id) return;
    try {
      await client.interrupt(id);
    } catch (error) {
      setProblem((error as Error).message);
    }
  }, [client, id]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && t.running && !voice.on && !document.querySelector(".pop, .side-open, .dlg")) void interrupt();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [t.running, interrupt]);

  const answer = async (approvalId: string, approved: boolean) => {
    if (!id) return;
    setT((prev) => answerApproval(prev, approvalId, approved));
    try {
      await client.answer(id, approvalId, approved);
    } catch (error) {
      setT((prev) => approvalFailed(prev, approvalId));
      setProblem(
        error instanceof ApiError && error.status === 404
          ? "That approval is no longer waiting."
          : (error as Error).message,
      );
    }
  };

  const secret = async (secretId: string, value: string | null) => {
    if (!id) return;
    setT((prev) => giveSecret(prev, secretId, value === null));
    try {
      await client.giveSecret(id, secretId, value);
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const reply = async (questionId: string, text: string | null) => {
    if (!id) return;
    setT((prev) => answerQuestion(prev, questionId, text));
    try {
      await client.answerQuestion(id, questionId, text);
    } catch (error) {
      const gone = error instanceof ApiError && error.status === 404;
      setT((prev) => questionFailed(prev, questionId, gone));
      if (!gone) setProblem((error as Error).message);
    }
  };

  /** On an orchestrator's page a session opens beside its list and panel. */
  const openSession = (sessionId: string) =>
    go(
      one
        ? { name: "orchestrators", id: one.id, session: sessionId === one.id ? null : sessionId }
        : { name: page ? "gary" : "chat", id: sessionId },
    );
  const backToMain = () => go(one ? { name: "orchestrators", id: one.id } : { name: "gary" });
  // Stop on a subagent's card, and Stop all while no turn runs (API 36): the daemon stops the
  // subagent, or every one of this chat; their report turn says which were stopped
  const backgroundApi = (health.api ?? 1) >= DELEGATE_BG_API;
  const stopChild = async (childId: string) => {
    try {
      await client.interrupt(childId);
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const stopChildren = async () => {
    if (!id) return;
    try {
      await client.interrupt(id);
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const child = Boolean(session?.parent_id);
  const waiting = useMemo(() => (sheetOn ? waitingIn(t) : []), [sheetOn, t]);

  // --- voice mode (lib/voice.ts): it takes the composer's place --------------------------------
  const voiceApi = (health.api ?? 1) >= VOICE_API;
  const voiceState = useVoice();
  const voiceOn = voiceState.phase !== "off";
  const voiceSettings = useCached<VoiceSettings>(
    voiceApi ? voiceKey(client) : null,
    () => client.voice(),
    [client],
    undefined,
    { persist: true },
  );
  const [voiceUsage, setVoiceUsage] = useState<VoiceUsage | null>(null);
  /** Why the mic button could not open voice mode, in one line. */
  const [voiceWhy, setVoiceWhy] = useState<string | null>(null);
  const voiceLive = useRef({ send, reply, interrupt, running: t.running, client });
  voiceLive.current = { send, reply, interrupt, running: t.running, client };
  const voiceHost = useMemo<VoiceHost>(
    () => ({
      get client() {
        return voiceLive.current.client;
      },
      send: async (text: string, language?: string) => {
        // a turn he interrupted may take a moment to end
        for (let i = 0; i < 50 && voiceLive.current.running; i++) {
          await new Promise((resolve) => window.setTimeout(resolve, 100));
        }
        return voiceLive.current.send(text, [], true, language ?? "");
      },
      answer: (questionId: string, text: string) => voiceLive.current.reply(questionId, text),
      interrupt: () => voiceLive.current.interrupt(),
    }),
    [],
  );
  useEffect(() => voice.attach(voiceHost), [voiceHost]);
  useEffect(() => voice.follow(t), [t]);
  useEffect(() => {
    if (link === "lost" || !online) voice.lost();
  }, [link, online]);
  // leaving the chat ends voice mode; a new chat getting its session does not
  const voiceChat = useRef(id);
  useEffect(() => {
    const before = voiceChat.current;
    voiceChat.current = id;
    if (before !== null && before !== id) voice.close();
  }, [id]);
  // closing the chat ends it too (a tick later: StrictMode mounts a chat twice in development)
  useEffect(() => {
    chatsOpen++;
    return () => {
      chatsOpen--;
      window.setTimeout(() => {
        if (chatsOpen === 0) voice.close();
      }, 0);
    };
  }, []);
  // the credits, when voice mode opens
  useEffect(() => {
    if (!voiceOn || (health.api ?? 1) < VOICE_USAGE_API) return;
    let alive = true;
    client.voiceUsage().then(
      (usage) => alive && setVoiceUsage(usage),
      () => undefined,
    );
    return () => {
      alive = false;
    };
  }, [voiceOn, client, health.api]);
  /** The mic button, the shortcut, Home and the palette: open voice mode, or say why not. */
  const waitingForSettings = useRef(false);
  const openVoice = useCallback(() => {
    if (voice.on) return;
    if (!voiceSettings.data && window.isSecureContext) {
      waitingForSettings.current = true;
      return;
    }
    const why = voiceBlocked(voiceSettings.data);
    setVoiceWhy(why);
    if (!why) voice.open(voiceHost);
  }, [voiceSettings.data, voiceHost]);
  const voiceHostNow = useRef(voiceHost);
  const openVoiceNow = useRef(openVoice);
  openVoiceNow.current = openVoice;
  useEffect(() => {
    if (voiceSettings.data && waitingForSettings.current) {
      waitingForSettings.current = false;
      openVoiceNow.current();
    }
  }, [voiceSettings.data]);
  useEffect(() => {
    if (voiceOn) setVoiceWhy(null);
  }, [voiceOn]);
  useEffect(() => {
    if (!voiceApi || child) return;
    const asked = () => {
      if (!takeVoiceRequest()) return;
      // opened already inside the tap (Home, the palette): this chat takes it over
      if (voice.on) voice.attach(voiceHostNow.current);
      else openVoiceNow.current();
    };
    asked();
    const key = (event: KeyboardEvent) => {
      if (event.code !== "Space" || !event.shiftKey || !(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      if (voice.on) voice.close();
      else openVoiceNow.current();
    };
    window.addEventListener(VOICE_EVENT, asked);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener(VOICE_EVENT, asked);
      window.removeEventListener("keydown", key);
    };
  }, [voiceApi, child]);

  /** A compaction ended that this window did not ask for (another device pressed Compact):
   * draw what it did. The agent's own, in a turn, comes in that turn's stream. */
  const compactionEnded = useRef<(sessionId: string, event: WireEvent) => void>(() => {});
  compactionEnded.current = (sessionId, event) => {
    if (idNow.current !== sessionId) return;
    void refreshSession();
    const result = event.result as { tokens_before: number; tokens_after: number; summarized: boolean } | null;
    if (!result || asking.has(sessionId) || runningNow.current) return;
    setT((prev) => ({
      ...applyEvent(prev, { type: "context_compacted", seq: 0, ...result }),
      contextTokens: result.tokens_after,
    }));
  };

  const compact = async () => {
    if (!id || compacting || asking.has(id)) return;
    const asked = id;
    asking.add(asked);
    askingChanged((n) => n + 1);
    setProblem(null);
    try {
      const { result } = await client.compact(asked);
      // another chat may be open by now: what came back is for the one that asked
      if (idNow.current === asked) {
        if (result) {
          setT((prev) =>
            applyEvent(prev, {
              type: "context_compacted",
              seq: 0,
              tokens_before: result.tokens_before,
              tokens_after: result.tokens_after,
              summarized: result.summarized,
            }),
          );
          setT((prev) => ({ ...prev, contextTokens: result.tokens_after }));
        } else {
          setProblem("Nothing to compact yet: the session is already small.");
        }
        await refreshSession();
      }
    } catch (error) {
      if (idNow.current === asked) setProblem((error as Error).message);
    } finally {
      asking.delete(asked);
      askingChanged((n) => n + 1);
    }
  };
  compactNow.current = compact;

  /** The mark on the context meter was moved: keep it as the default for every chat. */
  const setThreshold = async (share: number) => {
    const asked = id;
    try {
      const next = await client.changeConfig({ compression: { threshold: share } });
      put(configKey, next, { persist: true });
      invalidate(configKey);
      if (idNow.current === asked) {
        setSession((s) => (s ? { ...s, compact_at: Math.floor(s.context_window * share) } : s));
        await refreshSession();
      }
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const pickModel = async (model: string) => {
    if (!id) {
      setDraftModel(model);
      return;
    }
    try {
      setSession(await client.setModel(id, model));
      touch();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const pickEffort = async (effort: string | null) => {
    if (!id) {
      setDraftEffort(effort);
      return;
    }
    try {
      setSession(await client.setEffort(id, effort));
    } catch (error) {
      setProblem((error as Error).message);
    }
  };

  const agent = agentOf(agents, id ? (session?.agent ?? session?.profile) : draftAgent);
  const model = session?.model ?? draftModel ?? (agent.model || status?.model) ?? "";
  // voice mode: who talks, what waits for approval (also a subagent's), who works for it
  const voiceWho = whoTalks(voiceSettings.data, health.api ?? 1, model);
  /** The voice model or effort changed in the voice panel: kept by the daemon, as Settings does. */
  const changeVoice = async (change: { model?: string; effort?: string }) => {
    try {
      const saved = await client.changeConfig({ voice: change });
      if (saved.voice) put(voiceKey(client), saved.voice, { persist: true });
      void voiceSettings.reload();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  const voiceApproval = useMemo(() => firstApproval(t), [t]);
  const voiceHelpers = useMemo(() => workingChildren(t), [t]);
  const title = session ? sessionTitle(session.title, session.id) : id ? "…" : "New session";
  const blocks = groupBlocks(t.items);
  const waitingFirst = t.running && t.items[t.items.length - 1]?.kind === "user";
  const flow = useMemoryFlow({
    client,
    bank: agent.bank || null,
    sessionId: id,
    memory,
    running: t.running,
    // until the session's memory state has come (a new chat's first turn), the daemon's says
    enabled: Boolean(memory ? memory.enabled : status?.memory),
    storedTokens: session?.memory_tokens,
  });
  flowEvent.current = flow.handle;
  const quiff = useTurnQuiff({
    t,
    memory: Boolean(status?.memory),
    saving: Boolean(memoryNews && memory?.enabled && (memory.saving ?? 0) > 0),
    online,
  });
  /** Before a new chat's first message Quiff waits in the agent picker; after, it lives in the
   * transcript under the newest answer (a subagent's session has no composer: always there). */
  const inComposer = !child && blocks.length === 0 && (!id || newChat.current === id);
  // the render that draws the new message sends Quiff on its way there
  useLayoutEffect(() => {
    const start = takeOff.current;
    if (!start || inComposer) return;
    takeOff.current = null;
    flightKey.current += 1;
    setFlight({ key: flightKey.current, ...start, to: () => landing(slot.current), view: () => shown(feed.current) });
  });
  const flying = flight !== null || takeOff.current !== null;
  // while it leaves the composer, its place in the picker stays (empty), so the pill does not
  // jump under the crouch; the agent's dot comes when it has landed
  const leaving = !inComposer && Boolean((flight ?? takeOff.current)?.composer);
  // on his own page he stands at the top, by his name: never two on one screen
  const live = inComposer || isMain ? null : (
    <LiveQuiff
      q={quiff}
      colour={agent.colour}
      title={agent.name}
      hidden={flying}
      slot={slot}
      status={<LiveStatus quiff={quiff} memory={memory} />}
    />
  );
  const contextCard = (
    <ContextCard
      session={session}
      tokens={t.contextTokens ?? session?.context_tokens ?? null}
      running={t.running}
      compacting={compacting}
      onCompact={() => void compact()}
      compression={compression}
      onThreshold={session && compression ? setThreshold : undefined}
      memoryTokens={memory?.enabled ? flow.tokens : null}
    />
  );
  const garyName = one?.name || session?.orchestrator_ref?.name || made.main?.title || "Gary";
  const byGary = Boolean(session?.orchestrator_ref) || session?.made_by === "orchestrator";
  const lastBlock = blocks[blocks.length - 1];
  const liveIn = live && lastBlock && lastBlock.user === undefined ? lastBlock.key : null;

  return (
    <>
      <TopBar
        crumbs={
          <>
            {isMain ? (
              <b>{garyName}</b>
            ) : page ? (
              <button className="crumb-back" onClick={backToMain} title={`Back to ${garyName}`} data-testid="back-to-gary">
                {one ? <Icon name="back" small /> : <GaryMark label={`Back to ${garyName}`} />}
                <span>{garyName}</span>
              </button>
            ) : (
              <b className="crumb-root">Chat</b>
            )}
            {!isMain && <span className="sl">/</span>}
            {agent.id !== "gary" && (
              <i className="sagent" style={{ "--agent": agent.colour } as React.CSSProperties} data-testid="chat-agent">
                {agent.name}
              </i>
            )}
            {!isMain && <b data-testid="chat-title">{title}</b>}
          </>
        }
      >
        {/* the Claude plan's 5h and week windows (a chat on Grok: Grok's), while a chat is open */}
        <SessionPlan open={id !== null} model={model} />
        {/* Gary's page in a narrow window: his sessions fold away behind this */}
        {page && (
          <button
            {...part("button", "button-icon")} className="tb gside"
            aria-label={made.waiting.length ? `${garyName}'s sessions, ${made.waiting.length} waiting on you` : `${garyName}'s sessions`}
            aria-expanded={sideOpen}
            title={`${garyName}'s sessions`}
            onClick={() => setSideOpen((open) => !open)}
            data-testid="made-toggle"
          >
            <Icon name={sideOpen ? "x" : "lead"} small />
            {!sideOpen && made.waiting.length > 0 && <em aria-hidden="true">{made.waiting.length}</em>}
          </button>
        )}
        {/* only on a phone, where the list is folded away */}
        {hasList && <button
          {...part("button", "button-icon")} className="tb cnarrow"
          aria-label={page ? "Orchestrators" : "Sessions"}
          aria-expanded={listOpen}
          title={page ? "Orchestrators" : "Sessions"}
          onClick={() => setListOpen((open) => !open)}
          data-testid="sessions-toggle"
        >
          <Icon name={listOpen ? "x" : page ? "list" : "chat"} small />
        </button>}
        {!page && <button
          {...part("button", "button-icon")} className="tb cnarrow"
          aria-label="New chat"
          title="New chat"
          onClick={() => go({ name: "chat", id: null })}
          data-testid="new-chat-top"
        >
          <Icon name="plus" small />
        </button>}
        {id && !page && (
          <button
            ref={contextButton}
            {...part("button", "button-icon")} className="tb cnarrow"
            aria-label={compacting ? "Context, compacting" : "Context"}
            aria-expanded={contextOpen}
            title="Context"
            onClick={() => setContextOpen((open) => !open)}
            data-testid="context-toggle"
          >
            {compacting ? <Spinner /> : <Icon name="compress" small />}
          </button>
        )}
      </TopBar>
      <div
        ref={grid}
        className={`cgrid ${page ? (page.list ? "listed gpage opage" : "gpage") : "listed"}${listOpen ? " panes-open" : ""}${sideOpen ? " side-open" : ""}${panel ? " art-on" : ""}`}
        {...part("chat-columns")}
        style={panel ? ({ "--chat-fr": `${(1 - share).toFixed(3)}fr`, "--art-fr": `${share.toFixed(3)}fr` } as React.CSSProperties) : undefined}
      >
        {page ? (
          page.list?.(() => setListOpen(false))
        ) : (
          <SessionPane current={id} go={go} onOpen={() => setListOpen(false)} />
        )}
        {/* a phone: the dimmed chat behind the open list; a tap shuts it */}
        <button
          className="cscrim"
          aria-label={sideOpen || !page ? "Close sessions" : "Close the list"}
          tabIndex={-1}
          onClick={() => {
            setListOpen(false);
            setSideOpen(false);
          }}
          data-testid="sessions-scrim"
        />
        <section
          ref={chatBox}
          className={`chat${dragging ? " dragging" : ""}${isMain ? " gmain" : ""}`}
          onDragEnter={(e) => {
            if (canAttach && e.dataTransfer.types.includes("Files")) setDragging(true);
          }}
          onDragOver={(e) => {
            if (!canAttach || !e.dataTransfer.types.includes("Files")) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = "copy";
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
          }}
          onDrop={(e) => {
            if (!canAttach || !e.dataTransfer.files.length) return;
            e.preventDefault();
            setDragging(false);
            addFiles([...e.dataTransfer.files]);
          }}
        >
          {isMain && (
            <GaryHead
              made={made}
              name={garyName}
              turn={t.running ? quiff : null}
              status={<LiveStatus quiff={quiff} memory={memory} />}
              onSettings={page?.settings}
            />
          )}
          {isMain && one?.archived && <ArchivedStrip one={one} />}
          {byGary && !elsewhere && (
            <MadeStrip name={garyName} agent={agent.name} onPage={page ? undefined : () => go({ name: "gary" })} />
          )}
          {dragging && (
            <div className="dropzone" data-testid="dropzone">
              <Icon name="clip" />
              Drop to attach
            </div>
          )}
          <div
            className="feed"
            {...part("transcript")}
            ref={feed}
            data-testid="feed"
            data-calm=""
            onScroll={(e) => {
              const el = e.currentTarget;
              stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
              older.onScroll();
            }}
          >
            {!id && (
              <div className="empty-chat">
                <h2>New session</h2>
                <p>
                  {agent.name} answers with {model ? modelLabel(model) : "the default model"}. Type below
                  to start.
                </p>
              </div>
            )}
            {older.hidden > 0 && (
              <button {...part("button")} className="ab sm feed-earlier" onClick={older.earlier} data-testid="show-earlier">
                Show earlier messages
              </button>
            )}
            {session?.forked_from && older.hidden === 0 && (
              <div className="row-note fork-note" data-testid="forked-from">
                <Icon name="fork" small />
                Forked from{" "}
                {session.forked_from.title !== null ? (
                  <button
                    className="kopen"
                    onClick={() => openSession(session.forked_from!.id)}
                    data-testid="fork-origin"
                  >
                    {sessionTitle(session.forked_from.title, session.forked_from.id)}
                  </button>
                ) : (
                  "a chat that was deleted"
                )}
              </div>
            )}
            {drawnBlocks(blocks, older.hidden).map((block) =>
              block.user !== undefined ? (
                <UserBubble key={block.key} block={block} sessionId={id} gary={byGary ? garyName : undefined} />
              ) : (
                <GaryBlock
                  key={block.key}
                  agent={agent}
                  items={block.items}
                  label={answerLabel(
                    answerModels(t, block.all).model,
                    session?.model ?? "",
                    t.running && block.key === lastBlock?.key,
                    modelLabel,
                  )}
                  by={answerModels(t, block.all).by}
                  onAnswer={answer}
                  onQuestion={reply}
                  sessionId={id ?? null}
                  onSecret={secret}
                  openSession={openSession}
                  openArtifact={(artifactId, version) => setPanel({ id: artifactId, version: version ?? null })}
                  shownArtifact={panel?.id ?? null}
                  onStep={!t.running && block.key === lastBlock?.key ? sendStep : undefined}
                  stopChild={backgroundApi ? (childId) => void stopChild(childId) : undefined}
                  stopChildren={backgroundApi && !t.running ? () => void stopChildren() : undefined}
                  live={block.key === liveIn ? live : undefined}
                />
              ),
            )}
            {held?.id === id && (
              <div className="row-note fork-note" data-testid="message-waits">
                <Icon name="clock" small />
                Sent when this turn ends: {held.message.text || "your files"}
              </div>
            )}
            {waitingFirst && <GaryBlock items={[]} label="now" onAnswer={answer} agent={agent} live={live} />}
            {live && !liveIn && !waitingFirst && lastBlock && <LiveAlone live={live} />}
          </div>
          {(link !== "ok" || !online || problem) && (
            <div className={`banner${link === "lost" || problem ? " err" : ""}`} data-testid="banner">
              {link === "reconnecting" || (!online && t.running) ? <Spinner /> : <Icon name="x" small />}
              <span className="grow">
                {link === "reconnecting"
                  ? "The connection dropped. Attaching to the turn again…"
                  : link === "lost"
                    ? "The connection dropped and the daemon no longer has this turn. Reload the session to see what was saved."
                    : !online
                      ? "Gary does not answer. The app keeps trying."
                      : problem}
              </span>
              {problem && (
                <button {...part("button")} className="ab" onClick={() => setProblem(null)}>
                  Dismiss
                </button>
              )}
            </div>
          )}
          {child ? (
            <div {...part("card")} className="ro-foot glass" data-testid="subagent-note">
              <span>
                {t.running ? "A subagent at work. This page follows along." : "A subagent's session. Its report went to"}
              </span>
              {!t.running && session?.parent_id && (
                <button {...part("button")} className="ab" onClick={() => openSession(session.parent_id!)} data-testid="back-to-parent">
                  the parent session
                </button>
              )}
            </div>
          ) : voiceOn ? (
            <VoicePanel
              approval={voiceApproval}
              who={voiceWho}
              helpers={voiceHelpers}
              chatModel={model}
              pick={
                (health.api ?? 1) >= VOICE_THREE_API && voiceSettings.data && "read_only" in voiceSettings.data
                  ? { model: voiceSettings.data.model ?? "", effort: voiceSettings.data.effort ?? "", onChange: (change) => void changeVoice(change) }
                  : undefined
              }
              onAnswer={(approvalId, approved) => void answer(approvalId, approved)}
              onSettings={() => openSettings(go, "voice")}
              usage={voiceUsage}
            />
          ) : (
          <div className="composer glass" {...part("composer")}>
            {voiceWhy && (
              <div className="vwhy" role="status" data-testid="voice-why">
                <Icon name="mic" small />
                <span className="grow">{voiceWhy}</span>
                {window.isSecureContext && (
                  <button {...part("button")} className="ab" onClick={() => openSettings(go, "voice")} data-testid="voice-why-settings">
                    Settings &gt; Voice
                  </button>
                )}
                <button {...part("button", "button-icon")} className="tb sm" aria-label="Dismiss" onClick={() => setVoiceWhy(null)}>
                  <Icon name="x" small />
                </button>
              </div>
            )}
            <PendingFiles files={files} onRemove={removeFile} />
            <MessageInput
              boxRef={box}
              value={text}
              placeholder={
                t.running
                  ? `${agent.name} is working. Esc stops ${agent.id === "gary" ? "him" : "it"}.`
                  : isMain
                    ? `Tell ${garyName} what you want done …`
                  : id
                    ? `${byGary ? "Write" : "Reply"} to ${agent.name} …`
                    : `Ask ${agent.name} …`
              }
              ariaLabel="Message"
              onChange={type}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  if (!t.running) void send(text);
                }
              }}
              onFiles={canAttach ? addFiles : undefined}
              commands={id ? CHAT_COMMANDS : CHAT_COMMANDS.slice(0, 1)}
            />
            <div className="prow">
              <div className="ctools">
                {/* a new chat: the live Quiff waits here, by the agent you pick; once the chat
                    has begun it lives in the transcript and the picker shows the agent's colour */}
                {!isMain && <AgentPicker
                  agents={agents.length ? agents : [agent]}
                  agent={agent}
                  face={
                    inComposer || leaving ? (
                      <TurnQuiff q={quiff} colour={agent.colour} title={agent.name} hidden={leaving} />
                    ) : (
                      <i
                        className="agent-dot"
                        style={{ "--agent": agent.colour } as React.CSSProperties}
                        data-testid="agent-dot"
                        aria-hidden="true"
                      />
                    )
                  }
                  note={id ? "Another agent starts a new chat." : undefined}
                  onManage={() => openSettings(go, "agents")}
                  onPick={(a) => {
                    if (id) {
                      go({ name: "chat", id: null, agent: a.id });
                      return;
                    }
                    setDraftAgent(a.id);
                    setDraftModel(null);
                    setDraftEffort(null);
                  }}
                />}
                {canAttach && <AttachButtons onFiles={addFiles} onPaste={() => void pending.paste()} />}
                {model && <ModelPicker model={model} onPick={pickModel} className="pill sm" up compact />}
                <EffortPicker
                  effort={id ? (session?.effort ?? null) : draftEffort}
                  onPick={pickEffort}
                  className="pill sm"
                  up
                />
                {/* voice mode: with the pickers, so on a phone it wraps with them */}
                {voiceApi && !t.running && (
                  <button
                    className="pill sm mic"
                    {...part("composer-mic", "button")}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={openVoice}
                    aria-label="Talk with Gary"
                    title="Talk with Gary (Ctrl Shift Space)"
                    data-testid="voice-open"
                  >
                    <Icon name="mic" small />
                  </button>
                )}
              </div>
              {/* what Gary is doing shows by Quiff in the transcript; here only the hint */}
              <FitHint text={t.running ? "" : "Shift+Enter for a new line"} />
              {t.running ? (
                <button
                  className="ab"
                  {...part("composer-stop", "button", "button-danger")}
                  // the focus stays in the composer, so a phone's keyboard stays up
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => void interrupt()}
                  data-testid="stop"
                >
                  <Icon name="stop" small className="flush-stop" />
                  Stop
                </button>
              ) : (
                <button
                  className="gen"
                  {...part("composer-send", "button", "button-primary")}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => void send(text)}
                  disabled={(!text.trim() && !ready.length) || uploading}
                  data-testid="send"
                >
                  <Icon name="send" small className="flush-send" />
                  Send
                </button>
              )}
            </div>
          </div>
          )}
        </section>
        {sheetOn && <GuardDock waiting={waiting} onAnswer={(a, ok) => void answer(a, ok)} onSecret={(s, v) => void secret(s, v)} onQuestion={(q, a) => void reply(q, a)} />}
        {panel ? (
          <>
            <div
              className="art-split"
              role="separator"
              aria-orientation="vertical"
              aria-label="Panel width"
              tabIndex={0}
              data-testid="artifact-divider"
              onPointerDown={(e) => {
                const left = chatBox.current?.getBoundingClientRect().left ?? 0;
                const right = grid.current?.getBoundingClientRect().right ?? window.innerWidth;
                e.currentTarget.setPointerCapture(e.pointerId);
                document.body.classList.add("art-dragging");
                let last = share;
                const move = (ev: PointerEvent) => {
                  last = shareAt(ev.clientX, left, right);
                  setShare(last);
                };
                const up = () => {
                  document.body.classList.remove("art-dragging");
                  window.removeEventListener("pointermove", move);
                  window.removeEventListener("pointerup", up);
                  saveShare(last);
                };
                window.addEventListener("pointermove", move);
                window.addEventListener("pointerup", up);
              }}
              onKeyDown={(e) => {
                if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
                const next = clampShare(share + (e.key === "ArrowLeft" ? 0.03 : -0.03));
                setShare(next);
                saveShare(next);
              }}
            />
            <section {...part("card")} className="art-panel glass" data-testid="artifact-panel">
              <ArtifactViewer
                id={panel.id}
                version={panel.version}
                onVersion={(version) => setPanel({ id: panel.id, version })}
                onClose={() => setPanel(null)}
                go={go}
                onChanged={() => setPanel(null)}
              />
            </section>
          </>
        ) : (
        <section className={`rcol${page ? " grcol" : ""}`} {...part("side-panel")}>
          {page && (
            <MadePanel
              made={made}
              name={garyName}
              several={Boolean(one)}
              current={isMain ? null : id}
              front={front}
              tab={tab}
              setTab={setTab}
              open={(sessionId) => {
                setSideOpen(false);
                openSession(sessionId);
              }}
              openArtifact={(artifactId) => {
                setSideOpen(false);
                setPanel({ id: artifactId, version: null });
              }}
              onClose={() => setSideOpen(false)}
            />
          )}
          {(!page || tab === "context") && <>
          {memory?.enabled && (
            <MemoryFlowCard
              flow={flow.card}
              onOpen={
                session
                  ? () => {
                      // the session's memories are in its agent's bank
                      setMemoryBank(agent.bank || null);
                      go({ name: "memory", session: session.id });
                    }
                  : undefined
              }
            />
          )}
          {(!narrow || page) && contextCard}
          <SessionCard session={session} running={t.running} openSession={openSession} />
          {id && agentic && (
            <ProcessesCard
              processes={processes}
              client={client}
              sessionId={id}
              onChanged={(changed) =>
                setProcesses((all) => all.map((p) => (p.id === changed.id ? { ...p, ...changed } : p)))
              }
            />
          )}
          <ToolsCard t={t} />
          </>}
        </section>
        )}
        {contextOpen && narrow && (
          <div ref={contextSheet} className="ctxsheet" data-testid="context-sheet">
            {contextCard}
          </div>
        )}
        <MemoryFlowLayer fx={flow.fx} />
      </div>
      {flight && (
        <QuiffFlight
          key={flight.key}
          flight={flight}
          colour={agent.colour}
          rest={quiff.state}
          onDone={() => setFlight(null)}
        />
      )}
    </>
  );
}

/** What the live Quiff is doing, next to it in the transcript: the state and seconds while a
 * turn runs, then what memory does with it, or how it ended (once). */
function LiveStatus({ quiff, memory }: { quiff: TurnQuiffState; memory: MemoryState | null }) {
  if (quiff.running) {
    return (
      <span className="cstat live" data-testid="turn-label">
        <b>{QUIFF_LABEL[quiff.label]}</b>
        <em className="mono">{quiff.seconds ?? 0}s</em>
      </span>
    );
  }
  if (memory?.enabled && (memory.saving ?? 0) > 0) {
    return (
      <span className="cstat" data-testid="memory-status">
        saving to memory…
      </span>
    );
  }
  if (memory?.enabled && memory.last === "saved" && (memory.age ?? 99) < SAVED_SECONDS) {
    return (
      <span className="cstat saved" data-testid="memory-status">
        <Icon name="check" small />
        saved to memory
      </span>
    );
  }
  if (memory?.enabled && memory.last === "failed" && (memory.age ?? 99) < SAVED_SECONDS) {
    return <span className="cstat">could not save to memory</span>;
  }
  if (quiff.label === "done" || quiff.label === "error" || quiff.label === "sleeping") {
    return (
      <span className="cstat live after" data-testid="turn-label">
        <b>{QUIFF_LABEL[quiff.label]}</b>
      </span>
    );
  }
  return null;
}

/** The composer's hint, shown only while it fits whole beside the pickers and Send: a narrow
 * window hides it rather than cutting it off mid-word. */
function FitHint({ text }: { text: string }) {
  const box = useRef<HTMLSpanElement>(null);
  const words = useRef<HTMLSpanElement>(null);
  const [fits, setFits] = useState(true);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setFits(!words.current || words.current.scrollWidth <= el.clientWidth + 0.5);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [text]);
  return (
    <span className="cstat hint" ref={box} data-testid="composer-hint" data-fits={fits ? "1" : "0"}>
      <span ref={words} className={fits ? "" : "hint-off"} aria-hidden={fits ? undefined : true}>
        {text}
      </span>
    </span>
  );
}

/** Where the live Quiff stands right now, as a flight's start: its feet on screen and its size.
 * A jump from the composer, a hop from under an answer, a fade when Motion is reduced. */
function standing(
  root: HTMLElement | null,
  moving: boolean,
): { from: Point; fromSize: QuiffSize; composer: boolean; kind: FlightKind } | null {
  const el = root?.querySelector<HTMLElement>('[data-testid="turn-quiff"]');
  const canvas = el?.querySelector("canvas");
  if (!el || !canvas) return null;
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  const composer = el.dataset.place === "composer";
  return {
    from: feetOf(rect, "full", quiffBox("full"), 2),
    fromSize: "full",
    composer,
    kind: !moving ? "fade" : composer ? "jump" : "hop",
  };
}

/** Where a flight lands: the feet of the Quiff waiting under the new message (hidden till then). */
function landing(el: HTMLElement | null): Point | null {
  const canvas = el?.querySelector("canvas");
  const rect = canvas?.getBoundingClientRect();
  if (!rect || !rect.width || !rect.height) return null;
  return feetOf(rect, "full", quiffBox("full"), 2);
}

function shown(el: HTMLElement | null): { left: number; top: number; right: number; bottom: number } | null {
  const rect = el?.getBoundingClientRect();
  return rect ? { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom } : null;
}

/** The box the message is typed in: the textarea, or on a phone's browser the contenteditable. */
/** What the chat itself does when it is sent (see send); the skills join them in the menu. */
const CHAT_COMMANDS: SlashRow[] = [
  { name: "new", about: "Start a new chat", kind: "command" },
  { name: "compress", about: "Compact this chat now", kind: "command" },
];

function typedIn(box: HTMLTextAreaElement | null): HTMLElement | null {
  return box ?? document.querySelector<HTMLElement>(".composer .rich-input");
}
