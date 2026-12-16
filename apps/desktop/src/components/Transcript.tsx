/** A session's transcript and its side cards, shared by the desktop chat and the web UI's
 * read-only session view. */

import { Fragment, useEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref } from "react";
import type { AttachmentRef, GaryClient, MemoryState, NextStep, ProcessInfo, SessionDetail } from "../lib/api";
import { ArtifactCard } from "./Artifact";
import { Attachments } from "./Attachments";
import { useGary } from "../lib/context";
import { useTicker } from "../lib/hooks";
import { ago, compactNumber, duration, homePath, modelLabel, recallText } from "../lib/strings";
import { ASK_SMART, handoverText, routeMark, routedText } from "../lib/auto";
import {
  answeredBy,
  failed,
  findingGroups,
  findingPlace,
  GROUP_FROM,
  groupDoing,
  groupSummary,
  todoProgress,
  toolCounts,
  trustTooltip,
  visibleRows,
  type ChildRow,
  type Item,
  type ReviewItem,
  type ToolRow,
  type Transcript,
} from "../lib/transcript";
import type { TodoItem } from "../lib/api";
import { DotMeter, type MeterAdjust } from "./DotChart";
import { overTheMark, shareOf, type Compression } from "../lib/threshold";
import { HoldButton } from "./HoldButton";
import { GuardStub, askGary, useCardInk, type Ask } from "./Guard";
import { useLook } from "../lib/look";
import { Icon, Spinner, toolIcon } from "./Icons";
import { Markdown } from "./Markdown";
import { Quiff } from "./Quiff";
import { endState, quiffBox, toolState, toolTally, turnState, type QuiffState } from "../lib/quiff";
import { getPref } from "../lib/prefs";
import { part } from "../lib/parts";

export interface Block {
  key: string;
  user?: string;
  /** Files the user sent with the message. */
  attachments?: AttachmentRef[];
  /** Auto: where the owner sent it for once, and whether it is "Ask the smart model instead". */
  route?: "smart" | "fast";
  again?: boolean;
  items: Item[];
}

export function groupBlocks(items: Item[]): Block[] {
  const out: Block[] = [];
  for (const item of items) {
    if (item.kind === "user") {
      out.push({
        key: item.key,
        user: item.text,
        attachments: item.attachments,
        route: item.route,
        again: item.again,
        items: [],
      });
      continue;
    }
    const last = out[out.length - 1];
    if (last && last.user === undefined) last.items.push(item);
    else out.push({ key: `g-${item.key}`, items: [item] });
  }
  return out;
}

/** What the user sent: the text, and the files with it. */
export function UserBubble({
  block,
  sessionId,
  smart = "",
}: {
  block: Block;
  sessionId: string | null;
  /** The chat's smart model, for the mark on a message the owner sent to it (Auto). */
  smart?: string;
}) {
  if (block.again) {
    // "Ask the smart model instead": Gary's own words, so a small row and not the owner's bubble
    return (
      <div className="m me" data-testid="user-message" data-again="1" {...part("message", "message-user")}>
        <div className="row-note again-row" data-testid="again-row">
          <Icon name="refresh" small />
          {block.user}
        </div>
      </div>
    );
  }
  const mark = routeMark(block.route, smart);
  return (
    <div className="m me" data-testid="user-message" {...part("message", "message-user")}>
      {block.attachments?.length ? <Attachments files={block.attachments} sessionId={sessionId} /> : null}
      {block.user ? (
        <div className="bub glass" {...part("bubble")}>
          {block.user}
        </div>
      ) : null}
      {mark && (
        <span className="route-mark" data-testid="route-mark" data-route={block.route}>
          {mark}
        </span>
      )}
    </div>
  );
}

const AVATAR: QuiffState[] = ["idle"];
/** The box the full Quiff is drawn in: left and top of the idle body, in Quiff pixels. */
const FULL_BOX = quiffBox("full");

/** What a transcript can do besides showing: answer approvals (desktop only), answer
 * questions, and open a subagent's session. */
export interface TranscriptActions {
  /** Without it the transcript is read only: a waiting approval shows no buttons. */
  onAnswer?: (id: string, approved: boolean) => void;
  /** Answer a question the model asked; null leaves it to the model. */
  onQuestion?: (id: string, answer: string | null) => void;
  /** A secret input card: the value goes to the server, null cancels. */
  onSecret?: (id: string, value: string | null) => void;
  openSession?: (id: string) => void;
  /** Open an artifact (its card was clicked) in the panel beside the chat. */
  openArtifact?: (id: string, version?: number) => void;
  /** The artifact the panel shows now: its card is marked. */
  shownArtifact?: string | null;
  /** The session, for files the model sent (send_file). */
  sessionId?: string | null;
  /** Send a next step the owner tapped. Given only for the last answer, when no turn runs:
   * without it the step buttons are not drawn. */
  onStep?: (step: NextStep) => void;
}

export function GaryBlock({
  items,
  label,
  onAnswer,
  onQuestion,
  onSecret,
  openSession,
  openArtifact,
  shownArtifact,
  sessionId,
  onStep,
  agent,
  live,
  by,
  role,
  onAgain,
}: {
  items: Item[];
  label: string;
  /** Auto: whether the fast or the smart model wrote this answer (a chip by its name). */
  role?: "fast" | "smart" | null;
  /** Auto: "Ask the smart model instead", under a fast answer, for the last answer only. */
  onAgain?: () => void;
  /** The model that wrote on after the first one ("answered by"); from the items' own fallback
   * row when not given. */
  by?: string | null;
  /** Whose answer this is: the agent's name and Quiff in its colour (Gary when not given). */
  agent?: { name: string; colour: string } | null;
  /** The live Quiff, under the newest content: this answer's portrait steps aside for it. */
  live?: ReactNode;
} & TranscriptActions) {
  const actions: TranscriptActions = {
    onAnswer,
    onQuestion,
    onSecret,
    openSession,
    openArtifact,
    shownArtifact,
    sessionId,
    onStep,
  };
  return (
    <div className="m gary" {...part("message", "message-gary")}>
      <div className={`gav${live ? " tq-quiet" : ""}`} data-testid="answer-portrait" {...part("avatar")}>
        {/* a still portrait: the Quiff that lives sits under the newest answer (LiveQuiff) */}
        <Quiff
          state="idle"
          size="compact"
          scale={2}
          still
          states={AVATAR}
          title={agent?.name ?? "Gary"}
          colour={agent?.colour}
        />
      </div>
      <div className="gcol">
        <div className="gw" {...part("message-head")}>
          <b data-testid="answer-agent">{agent?.name ?? "Gary"}</b>
          <span className="mut" data-testid="answer-model">{label}</span>
          {role && (
            <span className="chip idle auto-role" data-testid="answer-role" data-role={role}>
              {role}
            </span>
          )}
          {(by === undefined ? answeredBy(items) : by) && (
            <span className="mut" data-testid="answered-by">
              answered by {modelLabel((by === undefined ? answeredBy(items) : by) ?? "")}
            </span>
          )}
        </div>
        {items.map((item) => (
          <Fragment key={item.key}>{renderItem(item, actions)}</Fragment>
        ))}
        {live}
        {onAgain && (
          <div className="next-steps" data-testid="again-steps">
            <button {...part("button")} className="ab" onClick={onAgain} data-testid="ask-smart">
              <Icon name="bolt" small />
              {ASK_SMART}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

/** The live Quiff with nothing of the answer above it yet (a turn stopped before Gary said
 * anything): in the answer column, under the message. */
export function LiveAlone({ live }: { live: ReactNode }) {
  return (
    <div className="m gary tq-alone">
      <div className="gav tq-quiet" />
      <div className="gcol">{live}</div>
    </div>
  );
}

/**
 * The live Quiff: in the composer before a chat's first message, then under the newest answer
 * in the transcript, which auto-scroll keeps in view however long the session: idling while Gary has
 * nothing to do, in the state the turn's events put it in while one runs (thinking, writing, a
 * command, reading, memory, waiting for an approval), done or error once when it ends, memory
 * while the turn is being saved, and asleep when Gary does not answer.
 */
export type TurnQuiffState = {
  state: QuiffState;
  /** What Quiff shows right now (a state is held a moment, so it can lag `state`). */
  label: QuiffState;
  running: boolean;
  /** Seconds since the turn started, while it runs. */
  seconds: number | null;
  onShow: (state: QuiffState) => void;
  onEnd: () => void;
};

/** What Quiff does for a session: the state machine behind the live Quiff (composer or transcript). */
export function useTurnQuiff({
  t,
  memory,
  saving = false,
  online = true,
}: {
  t: Transcript;
  /** Recall runs before the answer, so a turn starts in memory. */
  memory: boolean;
  /** The finished turn is being saved to memory. */
  saving?: boolean;
  online?: boolean;
}): TurnQuiffState {
  const [ending, setEnding] = useState<QuiffState | null>(null);
  const [shown, setShown] = useState<QuiffState | null>(null);
  const was = useRef(t.running);
  const started = useRef(Date.now());
  useEffect(() => {
    if (t.running && !was.current) started.current = Date.now();
    if (was.current && !t.running) setEnding(endState(t));
    if (t.running) setEnding(null);
    was.current = t.running;
    // Only the edge of running matters here; the transcript itself changes all the time.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [t.running]);
  const now = useTicker(t.running, 1000);
  // a call that started and ended between two renders still gets its moment
  const tally = toolTally(t);
  const counted = useRef(tally.count);
  const [flash, setFlash] = useState<QuiffState | null>(null);
  useEffect(() => {
    if (t.running && tally.count > counted.current && tally.newest) setFlash(toolState(tally.newest));
    counted.current = tally.count;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tally.count]);
  useEffect(() => {
    if (!flash) return;
    const timer = window.setTimeout(() => setFlash(null), 0);
    return () => window.clearTimeout(timer);
  }, [flash]);
  const state: QuiffState = t.running
    ? (flash ?? turnState(t, memory))
    : ending
      ? ending
      : !online
        ? "sleeping"
        : saving
          ? "memory"
          : "idle";
  return {
    state,
    label: shown ?? state,
    running: t.running,
    seconds: t.running ? Math.max(0, Math.floor((now - started.current) / 1000)) : null,
    onShow: setShown,
    onEnd: () => {
      setEnding(null);
      setShown(null);
    },
  };
}

/** The live Quiff on its own, small, for the composer's agent picker (a new chat, before the
 * first message). `hidden` while it flies: the flight overlay is the one on screen. */
export function TurnQuiff({
  q,
  colour,
  title,
  hidden = false,
}: {
  q: TurnQuiffState;
  colour?: string | null;
  title?: string;
  hidden?: boolean;
}) {
  return (
    <span
      className={`tquiff${hidden ? " tq-hide" : ""}`}
      data-testid={hidden ? undefined : "turn-quiff"}
      data-place="composer"
      data-state={q.label}
      data-running={q.running ? "1" : "0"}
    >
      <Quiff
        state={q.state}
        size="compact"
        scale={2}
        colour={colour}
        title={title}
        onShow={q.onShow}
        onEnd={q.onEnd}
      />
    </span>
  );
}

/**
 * The live Quiff in the transcript, under the newest content of the answer (like the working
 * mark under a reply in Claude's chat), full size, with what it is doing and for how long next
 * to it. `hidden` until a flight lands here: never two live Quiffs on screen.
 */
export function LiveQuiff({
  q,
  colour,
  title,
  status,
  hidden = false,
  slot,
}: {
  q: TurnQuiffState;
  colour?: string | null;
  title?: string;
  /** The words next to it: the state and seconds, or what memory is doing. */
  status?: ReactNode;
  hidden?: boolean;
  /** Where a flight lands: the Quiff's canvas box. */
  slot?: Ref<HTMLSpanElement>;
}) {
  return (
    <div className={`tq-live${hidden ? " tq-wait" : ""}`} data-testid="live-quiff" {...part("live")}>
      <span
        ref={slot}
        className={`tquiff tq-full${hidden ? " tq-hide" : ""}`}
        style={{ marginLeft: FULL_BOX[0] * 2, marginTop: FULL_BOX[1] }}
        data-testid={hidden ? undefined : "turn-quiff"}
        data-place="transcript"
        data-state={q.label}
        data-running={q.running ? "1" : "0"}
      >
        <Quiff
          state={q.state}
          size="full"
          scale={2}
          colour={colour}
          title={title}
          onShow={q.onShow}
          onEnd={q.onEnd}
        />
      </span>
      {status}
    </div>
  );
}

function renderItem(item: Item, actions: TranscriptActions) {
  switch (item.kind) {
    case "text":
      return <Markdown source={item.text} />;
    case "tools":
      return <ToolGroup rows={item.tools} actions={actions} />;
    case "question":
      return <TranscriptQuestion item={item} onQuestion={actions.onQuestion} />;
    case "secret":
      return <TranscriptSecret item={item} onSecret={actions.onSecret} />;
    case "computer":
      return <ComputerPanel url={item.url} ownerControl={item.ownerControl} />;
    case "artifact":
      return (
        <ArtifactCard
          item={item}
          onOpen={actions.openArtifact}
          open={Boolean(item.id && item.id === actions.shownArtifact)}
        />
      );
    case "job":
      return <JobRunNote item={item} />;
    case "process":
      return (
        <div className="row-note proc-note" data-testid="process-note" title={item.tail || item.text}>
          <Icon name="terminal" small />
          <span className="mono">{item.text}</span>
        </div>
      );
    case "skill":
      return (
        <div className="row-note" data-testid="skill-note">
          <Icon name="skills" small />
          {item.action === "loaded"
            ? "Used the skill "
            : item.action === "create"
              ? "Saved a new skill: "
              : "Changed the skill "}
          <span className="mono">{item.name}</span>
          {item.action !== "create" && item.file ? <span className="mut"> ({item.file})</span> : null}
          {item.action === "loaded" ? <span className="mut"> for this message</span> : null}
        </div>
      );
    case "recall":
      return (
        <div className="row-note" data-testid="recall-row">
          <Icon name="memory" small />
          {recallText(item.outcome, item.results, item.ms, item.score)}
        </div>
      );
    case "compacted":
      return (
        <div className="row-note">
          <Icon name="compress" small />
          {item.summarized ? "Compacted the session" : "Trimmed old tool output"}:{" "}
          {compactNumber(item.before)} → {compactNumber(item.after)} tokens
        </div>
      );
    case "sent":
      return <Attachments files={item.files} sessionId={actions.sessionId ?? null} big />;
    case "summary":
      return (
        <details {...part("card")} className="summary-card glass">
          <summary>
            <Icon name="compress" small />
            Earlier turns were summarized
          </summary>
          <Markdown source={item.text} />
        </details>
      );
    case "notice":
      return (
        <div className={`row-note${item.tone === "error" ? " err" : ""}`}>
          <Icon name={item.tone === "error" ? "x" : "stop"} small />
          {item.text}
        </div>
      );
    case "retry":
      return (
        <div className="row-note" data-testid="retry-row" title={item.reason}>
          <Icon name="refresh" small />
          {item.done
            ? `${modelLabel(item.model)} did not answer at first (${shortReason(item.reason)}). Tried again ${item.attempt} ${item.attempt === 1 ? "time" : "times"}.`
            : `${modelLabel(item.model)} did not answer (${shortReason(item.reason)}). Retrying in ${item.seconds} s, try ${item.attempt} of ${item.attempts}.`}
        </div>
      );
    case "handover":
      return (
        <div className="row-note handover-row" data-testid="handover-row" data-state={item.state} title={item.reason}>
          <Icon name="bolt" small />
          {handoverText(item.smart, item.reason, item.state === "done")}
        </div>
      );
    case "routed":
      return (
        <div className="row-note" data-testid="routed-row">
          <Icon name="bolt" small />
          {routedText(item.reason, item.smart)}
        </div>
      );
    case "fallback":
      return (
        <div className="row-note" data-testid="fallback-row" title={item.reason}>
          <Icon name="bolt" small />
          {modelLabel(item.model)} kept failing, so {modelLabel(item.fallback)} answers instead.
        </div>
      );
    case "project":
      return (
        <div className="row-note" data-testid="project-row" title={item.files.join("\n")}>
          <Icon name="file" small />
          {item.where === "message" ? "Read project instructions from the new directory: " : "Read project instructions: "}
          <span className="mono pfiles">{item.files.map(fileName).join(", ")}</span>
        </div>
      );
    case "todo":
      return <TodoList items={item.items} />;
    case "review":
      return <ReviewCard item={item} />;
    case "steps":
      return actions.onStep ? <NextSteps steps={item.steps} onStep={actions.onStep} /> : null;
    default:
      return null;
  }
}

/** The error in a few words: "error 529: Overloaded" rather than the provider's whole line. */
function shortReason(reason: string): string {
  const match = /error (\d{3})(?::\s*([^.]{0,40}))?/.exec(reason);
  if (match) return match[2] ? `${match[1]} ${match[2].trim()}` : match[1];
  if (/rate limit/i.test(reason)) return "rate limited";
  if (/reach/i.test(reason)) return "no connection";
  return reason.length > 48 ? `${reason.slice(0, 47)}…` : reason;
}

/** "~/code/gary/AGENTS.md" as "gary/AGENTS.md": the file and the folder it is in. */
function fileName(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.slice(-2).join("/");
}

const VERDICT: Record<string, { chip: string; text: string }> = {
  checking: { chip: "idle", text: "checking" },
  pass: { chip: "ok", text: "pass" },
  fix: { chip: "run", text: "fix" },
  error: { chip: "err", text: "failed" },
  stopped: { chip: "idle", text: "stopped" },
};

const SEVERITY_NAME: Record<string, string> = { blocker: "Blockers", should: "Should fix", nit: "Nits" };

/** Review after build: one round of the separate reviewer, its verdict and its findings. */
export function ReviewCard({ item }: { item: ReviewItem }) {
  const verdict = VERDICT[item.verdict] ?? VERDICT.error;
  const groups = findingGroups(item.findings);
  const files = item.files.length === 1 ? item.files[0] : `${item.files.length} files`;
  return (
    <div {...part("card")} className="review glass" data-testid="review-card" data-verdict={item.verdict}>
      <div className="review-h">
        <Icon name="shield" small />
        <b>Review</b>
        <span className="mut mono">round {item.round}</span>
        <span className={`chip ${verdict.chip}`} data-testid="review-verdict">
          {item.verdict === "checking" && <Spinner />}
          {verdict.text}
        </span>
      </div>
      {item.verdict === "checking" && item.files.length > 0 && (
        <div className="review-note mut" title={item.files.join("\n")}>
          Checking <span className="mono">{files}</span>
        </div>
      )}
      {item.error && <div className="review-note err">{item.error}</div>}
      {groups.map((group) => (
        <div key={group.severity} className={`review-g ${group.severity}`} data-severity={group.severity}>
          <div className="review-gh">
            {SEVERITY_NAME[group.severity] ?? group.severity}
            <em className="mono">{group.findings.length}</em>
          </div>
          <ul>
            {group.findings.map((finding, index) => (
              <li key={index} title={finding.fix ? `Fix: ${finding.fix}` : undefined}>
                {findingPlace(finding) && <span className="mono review-at">{findingPlace(finding)}</span>}
                <span>{finding.problem}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {item.verdict === "pass" && !groups.length && <div className="review-note mut">No findings.</div>}
      {item.fixing && <div className="review-note mut">Gary fixes the blocker and should findings now.</div>}
      {item.verdict === "fix" && !item.fixing && !item.error && (
        <div className="review-note mut" data-testid="review-open">
          No review rounds left. These findings stay open.
        </div>
      )}
    </div>
  );
}

/** What a next step will send, for Gary's own card: the words the model gets, not the button's. */
export function stepAsk(step: NextStep): Ask {
  if (step.action === "quality_gate") {
    return {
      title: "Run the quality gate?",
      lines: [
        step.prompt.trim() || "(no extra words)",
        "Gary runs the quality gate (tests, review, build, smoke test) and gets the words above with it.",
      ],
      yes: "Send",
    };
  }
  return { title: "Send this message to Gary?", lines: [step.prompt], yes: "Send" };
}

/**
 * Next steps under the last answer: a tap sends the step, its label as the message in the chat.
 * While a theme's stylesheet is worn a button's words can be anything, so a tap first shows, in
 * Gary's own card, the exact message it will send, and sends it only on the answer there.
 */
export function NextSteps({ steps, onStep }: { steps: NextStep[]; onStep: (step: NextStep) => void }) {
  const { sheetOn } = useLook();
  const asking = useRef(false);
  const tap = (step: NextStep) => {
    if (!sheetOn) return onStep(step);
    if (asking.current) return;
    asking.current = true;
    void askGary(stepAsk(step))
      .then((yes) => {
        if (yes) onStep(step);
      })
      .finally(() => {
        asking.current = false;
      });
  };
  return (
    <div className="next-steps" data-testid="next-steps">
      {steps.map((step, index) => (
        <button
          key={index}
          {...part("button")} className="ab"
          onClick={() => tap(step)}
          title={step.action === "quality_gate" ? "Runs the quality gate: tests, review, build, smoke test" : step.prompt}
          data-testid="next-step"
          data-action={step.action || undefined}
        >
          {step.action === "quality_gate" && <Icon name="shield" small />}
          {step.label}
        </button>
      ))}
    </div>
  );
}

/** The model's task list as a compact checklist. */
export function TodoList({ items }: { items: TodoItem[] }) {
  const { done, total } = todoProgress(items);
  return (
    <div {...part("card")} className="todo glass" data-testid="todo-list">
      <div className="todo-h">
        <b>Tasks</b>
        <em className="mono">
          {done}/{total}
        </em>
      </div>
      <ul>
        {items.map((item, index) => (
          <li key={index} className={`todo-i ${item.status}`} data-status={item.status}>
            <span className="todo-m">
              {item.status === "completed" ? (
                <Icon name="check" small />
              ) : item.status === "in_progress" ? (
                <i className="todo-dot" />
              ) : null}
            </span>
            <span className="todo-t">{item.content}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A secret in the transcript: the card, or a line where it was while the protected zone has it. */
function TranscriptSecret({
  item,
  onSecret,
}: {
  item: Extract<Item, { kind: "secret" }>;
  onSecret?: (id: string, value: string | null) => void;
}) {
  const { sheetOn } = useLook();
  const ink = useCardInk();
  if (sheetOn && item.state === "pending" && onSecret) return <GuardStub what="secret" />;
  return <SecretCard item={item} onSecret={onSecret} accept={ink?.accept} ink={ink} />;
}

/** The secret input card: a value for the server only (a card's security code, the Vault's
 * passphrase). It is never kept in the page after sending, and the transcript only says that it
 * was entered. */
export function SecretCard({
  item,
  onSecret,
  accept,
  ink,
}: {
  item: Extract<Item, { kind: "secret" }>;
  onSecret?: (id: string, value: string | null) => void;
  /** In the protected zone: may this control answer now (null), or why not. */
  accept?: (control: Element | null) => string | null;
  /** In the chat in another theme without a stylesheet: the card's own ink (useCardInk). */
  ink?: { className: string; style: CSSProperties } | null;
}) {
  const [value, setValue] = useState("");
  const [refused, setRefused] = useState<string | null>(null);
  const allowed = (control: Element | null) => {
    const why = accept?.(control) ?? null;
    setRefused(why);
    return !why;
  };
  const open = item.state === "pending" && onSecret;
  const label =
    item.secret === "cvc" ? "Security code" : item.secret === "passphrase" ? "Vault passphrase" : "Code";
  return (
    <div
      className={`question secret glass ${item.state}${ink ? ` ${ink.className}` : ""}`}
      style={ink?.style}
      data-ink-card={ink ? "" : undefined}
      data-testid="secret-card"
      data-state={item.state}
    >
      <div className="qh">
        <div className="qt">
          <b>
            <Icon name="lock" small /> {item.state === "pending" ? "Gary needs a value from you" : label}
          </b>
          <span>{item.prompt}</span>
          {item.origin && <span className="mono mut">{item.origin}</span>}
        </div>
      </div>
      {open ? (
        <form
          className="qform"
          onSubmit={(e) => {
            e.preventDefault();
            if (!value) return;
            if (!allowed(e.currentTarget.querySelector('[data-testid="secret-send"]'))) return;
            const sent = value;
            setValue("");
            onSecret(item.id, sent);
          }}
        >
          <input
            type="password"
            value={value}
            autoFocus
            autoComplete="off"
            inputMode={item.secret === "passphrase" ? "text" : "numeric"}
            onChange={(e) => setValue(e.target.value)}
            placeholder={label}
            aria-label={label}
            data-testid="secret-input"
          />
          <button {...part("button", "button-primary")} className="gen" type="submit" disabled={!value} data-testid="secret-send">
            Send to Gary's server
          </button>
          <button
            type="button"
            {...part("button")} className="ab"
            onClick={(e) => {
              if (allowed(e.currentTarget)) onSecret(item.id, null);
            }}
            data-testid="secret-cancel"
          >
            Cancel
          </button>
          <span className="fine">
            {refused ? `Not taken: ${refused}.` : "The model never sees it. Used once, never stored."}
          </span>
        </form>
      ) : item.state === "pending" ? (
        <div className="qa mut">Open Gary on the desktop or the web to continue.</div>
      ) : (
        <div className="qa" data-testid="secret-outcome">
          {item.state === "sending" && <Spinner />}
          {item.state === "entered" || item.state === "sending"
            ? item.secret === "cvc"
              ? "Security code entered."
              : `${label} entered.`
            : item.state === "timeout"
              ? "No answer; nothing was entered."
              : "Cancelled; nothing was entered."}
        </div>
      )}
    </div>
  );
}

/** A small live view of Gary's computer while a turn uses it; the Computer screen has the
 * full one and the take-over button. */
function ComputerPanel({ url, ownerControl }: { url: string; ownerControl: boolean }) {
  const { client } = useGary();
  const [frame, setFrame] = useState<string | null>(null);
  useEffect(() => {
    const stop = client.computerFrames((next) => {
      if (next.type === "frame" && next.data) setFrame(String(next.data));
    }, 2);
    return stop;
  }, [client]);
  return (
    <div {...part("card")} className="cpanel glass" data-testid="computer-panel">
      <div className="cpanel-h">
        <Icon name="computer" small />
        <span className="mono mut">{url || "Gary's computer"}</span>
        {ownerControl && <span className="chip wait">you have control</span>}
        <a {...part("button")} className="ab sm" href="#/computer">
          Open
        </a>
      </div>
      {frame ? (
        <img src={`data:image/jpeg;base64,${frame}`} alt="Gary's computer, live" />
      ) : (
        <div className="cpanel-empty">
          <Spinner />
        </div>
      )}
    </div>
  );
}

/** A question in the transcript: the card, or a line where it was while the protected zone has it. */
function TranscriptQuestion({
  item,
  onQuestion,
}: {
  item: Extract<Item, { kind: "question" }>;
  onQuestion?: (id: string, answer: string | null) => void;
}) {
  const { sheetOn } = useLook();
  if (sheetOn && item.state === "pending" && onQuestion) return <GuardStub what="question" />;
  return <QuestionCard item={item} onQuestion={onQuestion} />;
}

/** A question the model asked (clarify): choices as buttons, or the user's own words. */
export function QuestionCard({
  item,
  onQuestion,
  accept,
}: {
  item: Extract<Item, { kind: "question" }>;
  onQuestion?: (id: string, answer: string | null) => void;
  /** In the protected zone: may this control answer now (null), or why not. */
  accept?: (control: Element | null) => string | null;
}) {
  const [text, setText] = useState("");
  const [refused, setRefused] = useState<string | null>(null);
  const open = item.state === "pending" && onQuestion;
  const give = (control: Element | null, answer: string | null) => {
    const why = accept?.(control) ?? null;
    setRefused(why);
    if (!why) onQuestion?.(item.id, answer);
  };
  return (
    <div className={`question glass ${item.state}`} data-testid="question" data-state={item.state}>
      <div className="qh">
        <div className="qt">
          <b>{item.state === "pending" ? "Gary asks" : "Gary asked"}</b>
          <span>{item.question}</span>
        </div>
      </div>
      {open ? (
        <>
          {item.choices.length > 0 && (
            <div className="qchoices">
              {item.choices.map((choice) => (
                <button
                  key={choice}
                  {...part("button")} className="ab"
                  onClick={(e) => give(e.currentTarget, choice)}
                  data-testid="question-choice"
                >
                  {choice}
                </button>
              ))}
            </div>
          )}
          <form
            className="qform"
            onSubmit={(e) => {
              e.preventDefault();
              if (text.trim()) give(e.currentTarget.querySelector('[data-testid="question-send"]'), text.trim());
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={item.choices.length ? "Or type your own answer" : "Type your answer"}
              aria-label="Your answer"
              data-testid="question-input"
            />
            <button {...part("button", "button-primary")} className="gen" type="submit" disabled={!text.trim()} data-testid="question-send">
              Answer
            </button>
            <button type="button" {...part("button")} className="ab" onClick={(e) => give(e.currentTarget, null)} data-testid="question-skip">
              Let Gary decide
            </button>
            {refused && (
              <span className="fine" data-testid="question-refused">
                Not taken: {refused}.
              </span>
            )}
          </form>
        </>
      ) : item.state === "pending" ? (
        <div className="qa mut">Waiting for an answer in the terminal or the app.</div>
      ) : (
        <div className="qa" data-testid="question-answer">
          {item.state === "sending" && <Spinner />}
          {item.state === "stopped" && !item.answer ? (
            <span className="mut">Not answered.</span>
          ) : (
            <>
              <span className="mut">Answer:</span> <b>{item.answer ?? ""}</b>
            </>
          )}
        </div>
      )}
    </div>
  );
}

const CHILD_STATE: Record<string, string> = {
  queued: "waiting",
  running: "working",
  done: "done",
  failed: "failed",
  timeout: "out of time",
  stopped: "stopped",
};

/** The subagents of one delegate call, live under its row. */
function Children({
  rows,
  now,
  actions,
}: {
  rows: ChildRow[];
  now: number;
  actions: TranscriptActions;
}) {
  // while a theme's stylesheet is worn, the protected zone has the approvals (components/Guard.tsx);
  // in another theme without one, the card wears its own ink (useCardInk)
  const { sheetOn } = useLook();
  const ink = useCardInk();
  return (
    <div className="kids" data-testid="subagents">
      {rows.map((child) => {
        const live = child.state === "running" || child.state === "queued";
        const time = live
          ? child.startedAt !== undefined && child.state === "running"
            ? duration(Math.max(0, (now - child.startedAt) / 1000))
            : ""
          : child.seconds !== undefined
            ? duration(child.seconds)
            : "";
        return (
          <Fragment key={child.id}>
            <div className={`kid ${child.state}`} data-testid="subagent" data-state={child.state} data-child={child.id}>
              <span className={`tic ${child.state === "done" ? "ok" : live ? "run" : child.state === "stopped" ? "stop" : "err"}`}>
                {live ? <Spinner /> : <Icon name={child.state === "done" ? "check" : child.state === "stopped" ? "stop" : "x"} small />}
              </span>
              <span className="kn">{child.name}</span>
              <span className="kd" title={child.error || child.goal}>
                {live ? child.doing || CHILD_STATE[child.state] : child.error || CHILD_STATE[child.state] || child.state}
              </span>
              <em className="mono">{time}</em>
              {actions.openSession && (
                <button className="kopen" onClick={() => actions.openSession?.(child.id)} data-testid="open-subagent">
                  Open
                </button>
              )}
            </div>
            {child.approval?.state === "pending" && !actions.onAnswer && (
              <div className="approval kid-ap" data-testid="approval">
                <div className="why">
                  <b>
                    <Icon name="shield" small />
                    {child.name} waits for approval
                  </b>
                  <span className="mono">{child.approval.summary}</span>
                  <span>{child.approval.reason}. Answer it in the terminal or the desktop app.</span>
                </div>
              </div>
            )}
            {child.approval?.state === "pending" && actions.onAnswer && sheetOn && <GuardStub what="approval" />}
            {child.approval?.state === "pending" && actions.onAnswer && !sheetOn && (
              <div
                className={`approval kid-ap${ink ? ` ${ink.className}` : ""}`}
                style={ink?.style}
                data-ink-card={ink ? "" : undefined}
                data-testid="approval"
              >
                <div className="why">
                  <b>
                    <Icon name="shield" small />
                    Approve this {child.approval.name === "terminal" ? "command" : "action"} from {child.name}?
                  </b>
                  <span className={ink ? "mono gz-command" : "mono"}>{child.approval.summary}</span>
                  <span>{child.approval.reason}</span>
                </div>
                <button {...part("button", "button-danger")} className="ab danger" onClick={() => actions.onAnswer?.(child.approval!.id, false)} data-testid="deny">
                  Deny
                </button>
                <HoldButton onDone={() => actions.onAnswer?.(child.approval!.id, true)} testId="approve" accept={ink?.accept} />
              </div>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}

function ToolGroup({
  rows,
  actions,
}: {
  rows: ToolRow[];
  actions: TranscriptActions;
}) {
  const live = rows.some(
    (r) =>
      r.status === "running" ||
      r.status === "waiting" ||
      Boolean(r.children?.some((c) => c.state === "running" || c.state === "queued")),
  );
  const now = useTicker(live, 200);
  const [open, setOpen] = useState(() => getPref("toolsOpen"));
  const grouped = rows.length >= GROUP_FROM;
  const shown = visibleRows(rows, open);
  const failures = rows.filter(failed).length;
  const doing = groupDoing(rows);
  const first = rows.find((r) => r.startedAt !== undefined)?.startedAt;
  const total = live
    ? first !== undefined
      ? duration(Math.max(0, (now - first) / 1000))
      : ""
    : rows.every((r) => r.seconds !== undefined)
      ? duration(rows.reduce((sum, r) => sum + (r.seconds ?? 0), 0))
      : "";
  return (
    <div
      className={`tools glass${grouped ? " grouped" : ""}${open ? " open" : ""}`}
      {...part("tool-group")}
      data-testid="tools"
      data-count={rows.length}
      data-calls={rows.map((r) => r.id).join(" ")}
    >
      {grouped && (
        <button
          className={`tgh${live ? " now" : ""}`}
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          data-testid="tool-group"
          data-live={live ? "1" : "0"}
        >
          {live ? (
            <span className="tic run">
              <Spinner />
            </span>
          ) : failures === rows.length ? (
            <span className="tic err">
              <Icon name="x" small />
            </span>
          ) : (
            <span className="tic ok">
              <Icon name="check" small />
            </span>
          )}
          <span className="tgs" data-testid="tool-group-summary">
            {groupSummary(rows)}
            {doing && <span className="tgd"> · {doing}</span>}
          </span>
          {failures > 0 && <span className="tgf mono">{failures} failed</span>}
          <em className="mono">{total}</em>
          <Icon name="chevron" small className="tgc" />
        </button>
      )}
      {shown.map((row) => (
        <ToolLine key={row.id} row={row} now={now} actions={actions} />
      ))}
    </div>
  );
}

/** The rule's reason, and the trust check's when it says something more. */
export function approvalWhy(approval: { reason: string; trustReason?: string }): string {
  const trust = approval.trustReason;
  if (!trust || trust === approval.reason) return approval.reason;
  return approval.reason ? `${approval.reason}. ${trust}` : trust;
}

function ToolLine({
  row,
  now,
  actions,
}: {
  row: ToolRow;
  now: number;
  actions: TranscriptActions;
}) {
  const onAnswer = actions.onAnswer;
  const { sheetOn } = useLook();
  const ink = useCardInk();
  const active = row.status === "running" || row.status === "waiting";
  const icon =
    row.status === "ok" ? (
      <span className="tic ok">
        <Icon name="check" small />
      </span>
    ) : active ? (
      <span className="tic run">
        <Spinner />
      </span>
    ) : row.status === "stopped" ? (
      <span className="tic stop">
        <Icon name="stop" small />
      </span>
    ) : (
      <span className="tic err">
        <Icon name="x" small />
      </span>
    );
  const time = active
    ? row.status === "waiting"
      ? "waiting"
      : duration(Math.max(0, (now - (row.startedAt ?? now)) / 1000))
    : row.status === "denied"
      ? "denied"
      : row.seconds !== undefined
        ? duration(row.seconds)
        : "";
  return (
    <>
      <div
        className={`tl${active ? " now" : ""}`}
        data-testid="tool-row"
        data-status={row.status}
        data-call-id={row.id}
        {...part("tool")}
      >
        {icon}
        <span className="tn">{row.name}</span>
        <span className="ta" title={row.preview || row.summary}>
          {row.summary || row.preview}
        </span>
        {row.trust && (
          <span className="chip trust mono" title={trustTooltip(row.trust)} data-testid="trust-chip">
            <Icon name="shield" small />
            checked
          </span>
        )}
        <em className="mono">{time}</em>
      </div>
      {row.approval?.state === "pending" && !onAnswer && (
        <div className="approval" data-testid="approval">
          <div className="why">
            <b>
              <Icon name="shield" small />
              Waiting for approval
            </b>
            <span>
              {approvalWhy(row.approval)}. Answer it in the terminal or the desktop app.
            </span>
          </div>
        </div>
      )}
      {row.approval?.state === "pending" && onAnswer && sheetOn && <GuardStub what="approval" />}
      {row.approval?.state === "pending" && onAnswer && !sheetOn && (
        <div
          className={`approval${ink ? ` ${ink.className}` : ""}`}
          style={ink?.style}
          data-ink-card={ink ? "" : undefined}
          data-testid="approval"
        >
          <div className="why">
            <b>
              <Icon name="shield" small />
              Approve this {row.name === "terminal" ? "command" : "action"}?
            </b>
            {ink && (
              // the row above writes it in the theme's colours: here it is in the card's own
              <span className="mono gz-command" data-testid="approval-command">
                {row.preview || row.summary}
              </span>
            )}
            <span data-testid="approval-reason">{approvalWhy(row.approval)}</span>
          </div>
          <button {...part("button", "button-danger")} className="ab danger" onClick={() => onAnswer(row.id, false)} data-testid="deny">
            Deny
          </button>
          <HoldButton onDone={() => onAnswer(row.id, true)} testId="approve" accept={ink?.accept} />
        </div>
      )}
      {row.children?.length ? <Children rows={row.children} now={now} actions={actions} /> : null}
    </>
  );
}

export function SessionCard({
  session,
  running,
  openSession,
}: {
  session: SessionDetail | null;
  running: boolean;
  openSession?: (id: string) => void;
}) {
  return (
    <div {...part("card")} className="card glass" data-testid="session-card">
      <div className="ch">
        <b>Session</b>
        <em className={running ? "o" : ""}>{running ? "running" : session ? "idle" : "new"}</em>
      </div>
      {session ? (
        <>
          {session.parent_id && (
            <div className="kv" data-testid="session-parent">
              <span>Subagent of</span>
              {openSession ? (
                <button className="linkish" onClick={() => openSession(session.parent_id!)} data-testid="open-parent">
                  its parent session
                </button>
              ) : (
                <b className="mono">{session.parent_id.slice(-8)}</b>
              )}
            </div>
          )}
          {session.auto ? (
            <>
              <div className="kv">
                <span>Model</span>
                <b data-testid="session-model">Auto</b>
              </div>
              <div className="kv">
                <span>Smart model</span>
                <b data-testid="session-smart-model">{modelLabel(session.model)}</b>
              </div>
            </>
          ) : (
            <div className="kv">
              <span>Model</span>
              <b data-testid="session-model">{modelLabel(session.model)}</b>
            </div>
          )}
          {(session.models_used ?? []).some((m) => m !== session.model) && (
            <div className="kv" data-testid="session-answered-by">
              <span>Also used</span>
              <b title={(session.models_used ?? []).join(", ")}>
                {(session.models_used ?? [])
                  .filter((m) => m !== session.model)
                  .map(modelLabel)
                  .join(", ")}
              </b>
            </div>
          )}
          <div className="kv">
            <span>Effort</span>
            <b className="mono">{session.effort ?? "default"}</b>
          </div>
          <div className="kv">
            <span>Directory</span>
            <b className="mono" title={session.cwd}>
              {session.cwd ? homePath(session.cwd) : "daemon's"}
            </b>
          </div>
          <div className="kv" data-testid="session-instructions">
            <span>Instructions</span>
            <b className="mono" title={(session.context_files ?? []).map((f) => f.path).join("\n")}>
              {session.context_files?.length
                ? session.context_files.map((f) => f.path.split("/").pop()).join(", ")
                : "none"}
            </b>
          </div>
          {session.skill_changes?.length ? (
            <div className="kv" data-testid="session-skills">
              <span>Skills changed</span>
              <b className="mono" title={session.skill_changes.map((c) => `${c.action} ${c.name} ${c.file}`).join("\n")}>
                {[...new Set(session.skill_changes.map((c) => c.name))].join(", ")}
              </b>
            </div>
          ) : null}
          <div className="kv">
            <span>Messages</span>
            <b className="mono">{session.message_count}</b>
          </div>
          <div className="kv">
            <span>Tokens</span>
            <b className="mono">{compactNumber(session.usage.total_tokens)}</b>
          </div>
          <div className="kv">
            <span>Started</span>
            <b className="mono">{ago(session.created_at)}</b>
          </div>
        </>
      ) : (
        <div className="none">Starts with your first message.</div>
      )}
    </div>
  );
}

export function ToolsCard({ t }: { t: Transcript }) {
  const counts = toolCounts(t);
  const total = counts.reduce((sum, [, n]) => sum + n, 0);
  return (
    <div {...part("card")} className="card glass" data-testid="tools-card">
      <div className="ch">
        <b>Tools used</b>
        <em>{total}</em>
      </div>
      {counts.length === 0 && <div className="none">None yet.</div>}
      {counts.slice(0, 6).map(([name, count]) => (
        <div className="tu" key={name}>
          <Icon name={toolIcon(name)} small />
          <span>{name}</span>
          <em className="mono">{count}</em>
        </div>
      ))}
    </div>
  );
}

export function ContextCard({
  session,
  tokens,
  running,
  compacting,
  onCompact,
  memoryTokens,
  compression,
  onThreshold,
}: {
  session: SessionDetail | null;
  tokens: number | null;
  running: boolean;
  compacting: boolean;
  /** Without it there is no Compact button (the web UI only reads). */
  onCompact?: () => void;
  /** About how many tokens recall put into the session; no row when not known. */
  memoryTokens?: number | null;
  /** The compaction setting and its bounds (API 32). With `onThreshold` the meter's mark moves. */
  compression?: Compression | null;
  /** Keep a new level (a share of the window, 0 to 1) as the default for every chat. */
  onThreshold?: (share: number) => Promise<void>;
}) {
  const size = session?.context_window ?? 0;
  const share = size && tokens ? tokens / size : 0;
  const percent = share > 0 ? Math.max(1, Math.round(share * 100)) : 0;
  /** The level a pointer or key is at, until it is kept (whole percent). */
  const [preview, setPreview] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const kept = session && size ? session.compact_at / size : undefined;
  const markAt = preview !== null ? preview / 100 : kept;
  const markPercent = markAt === undefined ? 0 : Math.round(markAt * 100);
  const off = compression?.enabled === false;
  const over =
    !off && !compacting && markAt !== undefined && overTheMark(tokens, size, Math.floor(size * markAt), preview === null ? session?.compact_due : undefined);
  /** The newest level asked to be kept: an older save that ends later must not clear its preview. */
  const newest = useRef(0);
  const keep = async (level: number) => {
    const mine = ++newest.current;
    setPreview(level);
    if (!onThreshold || (kept !== undefined && Math.round(kept * 100) === level)) return setPreview(null);
    setSaving(true);
    try {
      await onThreshold(shareOf(level));
    } finally {
      if (newest.current === mine) {
        setSaving(false);
        setPreview(null);
      }
    }
  };
  const adjust: MeterAdjust | undefined =
    compression && onThreshold && session && size
      ? {
          min: compression.min,
          max: compression.max,
          label: "Compaction threshold",
          describe: (level) => `${level} percent of the context window`,
          onPreview: setPreview,
          onCommit: (level) => void keep(level),
          onCancel: () => setPreview(null),
          busy: saving,
        }
      : undefined;
  return (
    <div {...part("card")} className="card glass" data-testid="context-card">
      <div className="ch">
        <b>Context</b>
        <em className="mono">{session ? `${percent}%` : "–"}</em>
      </div>
      <DotMeter share={share} columns={24} rows={6} markAt={markAt} label={`Context ${percent}% full`} adjust={adjust} />
      <div className="cx">
        <span>{tokens ? `${compactNumber(tokens)} of ${compactNumber(size)}` : "empty"}</span>
        <span data-testid="compact-at" className={preview !== null ? "o" : undefined}>
          {markAt ? `compacts at ${markPercent}%` : ""}
        </span>
      </div>
      {over && (
        <div className="cx-over" role="status" data-testid="over-the-mark">
          {preview !== null || !running
            ? "Over the mark. This chat is compacted with your next message."
            : "Over the mark. This chat is compacted at its next step."}
        </div>
      )}
      {off && (
        <div className="cx-over off" data-testid="compaction-off">
          Compaction is off in the config.
        </div>
      )}
      {memoryTokens !== undefined && memoryTokens !== null && (
        <div className="kv cx-mem" data-testid="context-memory">
          <span>Memory in context</span>
          <b className="mono">
            {memoryTokens.toLocaleString("en")} {memoryTokens === 1 ? "token" : "tokens"}
          </b>
        </div>
      )}
      {onCompact && (
        <div className="acts">
          <button
            {...part("button")}
            className="ab"
            onClick={onCompact}
            disabled={!session || running || compacting}
            aria-busy={compacting || undefined}
            data-testid="compact"
          >
            {compacting ? <Spinner /> : <Icon name="compress" small />}
            {compacting ? "Compacting…" : "Compact now"}
          </button>
        </div>
      )}
    </div>
  );
}

export function MemoryCard({ memory, onOpen }: { memory: MemoryState; onOpen?: () => void }) {
  return (
    <div {...part("card")} className="card glass" data-testid="memory-card">
      <div className="ch">
        <b>Memory</b>
        <em className={(memory.saving ?? 0) > 0 ? "o" : ""}>
          {(memory.saving ?? 0) > 0 ? "saving" : "on"}
        </em>
      </div>
      <div className="kv">
        <span>From this session</span>
        <b className="mono">{memory.count ?? "–"}</b>
      </div>
      <div className="kv">
        <span>Last save</span>
        <b>{memory.last || "none yet"}</b>
      </div>
      {onOpen && (
        <div className="acts">
          <button {...part("button")} className="ab" onClick={onOpen} data-testid="open-memory">
            <Icon name="memory" small />
            Show in Memory
          </button>
        </div>
      )}
    </div>
  );
}

function age(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
}

/** The session's background processes: what runs and for how long, how the rest ended, a
 * Stop for each running one, and its latest output on a click. */
export function ProcessesCard({
  processes,
  client,
  sessionId,
  onChanged,
}: {
  processes: ProcessInfo[];
  client: GaryClient;
  sessionId: string;
  onChanged: (process: ProcessInfo) => void;
}) {
  const running = processes.filter((p) => p.state === "running").length;
  const now = useTicker(running > 0, 1000);
  const [open, setOpen] = useState<string | null>(null);
  const [tail, setTail] = useState<string>("");
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const show = async (id: string) => {
    if (open === id) {
      setOpen(null);
      return;
    }
    setOpen(id);
    setTail("");
    try {
      setTail((await client.process(sessionId, id, 4096)).tail ?? "");
    } catch (error) {
      setTail((error as Error).message);
    }
  };
  const stop = async (id: string) => {
    setBusy(id);
    setProblem(null);
    try {
      const process = processes.find((p) => p.id === id);
      const yes = await askGary({
        title: "Stop this process?",
        lines: [process?.command ?? id, "It is killed; what it was doing cannot be picked up again."],
        yes: "Stop it",
        danger: true,
      });
      if (!yes) return;
      const done = await client.killProcess(sessionId, id);
      onChanged(done);
      if (open === id) setTail(done.tail ?? tail);
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <div {...part("card")} className="card glass" data-testid="processes-card">
      <div className="ch">
        <b>Processes</b>
        <em className={running ? "o" : ""}>{running ? `${running} running` : processes.length ? "none running" : "none"}</em>
      </div>
      {processes.length === 0 && <div className="none">Gary starts servers and long builds here.</div>}
      {processes.map((p) => (
        <Fragment key={p.id}>
          <div className={`proc ${p.state}`} data-testid="process" data-state={p.state}>
            <button className="pname" onClick={() => void show(p.id)} title={p.command} aria-expanded={open === p.id}>
              <span className={`pdot ${p.state}`} />
              <span className="mono pid">{p.id}</span>
              <span className="mono pcmd">{p.command}</span>
            </button>
            <em className="mono">
              {p.state === "running"
                ? age(now / 1000 - p.started)
                : p.state === "killed"
                  ? "stopped"
                  : `exit ${p.exit_code}`}
            </em>
            {p.state === "running" && (
              <button {...part("button")} className="ab sm" onClick={() => void stop(p.id)} disabled={busy === p.id} data-testid="stop-process">
                {busy === p.id ? <Spinner /> : <Icon name="stop" small />}
                Stop
              </button>
            )}
          </div>
          {open === p.id && (
            <pre className="ptail mono" data-testid="process-tail">
              {tail || "No output yet."}
            </pre>
          )}
        </Fragment>
      ))}
      {problem && <div className="none err">{problem}</div>}
    </div>
  );
}

/** A scheduled job ran in this chat: its line, and what it was given, opened on a click. */
function JobRunNote({ item }: { item: Extract<Item, { kind: "job" }> }) {
  const [open, setOpen] = useState(false);
  const [name, ...rest] = item.line.split(" · ");
  return (
    <>
      <div className="jobnote" data-testid="job-note">
        <Icon name="jobs" small />
        <b>{name}</b>
        <span>{rest.join(" · ")}</span>
        {item.detail && (
          <button onClick={() => setOpen(!open)} aria-expanded={open} data-testid="job-note-toggle">
            {open ? "hide" : "what it was given"}
          </button>
        )}
      </div>
      {open && <div className="jobnote-body">{unwrapData(item.detail)}</div>}
    </>
  );
}

/** Script output arrives in a data block; show its text without the wrapper notice. */
function unwrapData(text: string): string {
  return text
    .replace(/<untrusted_data[^>]*>\n[^\n]*\n/g, "")
    .replace(/\n?<\/untrusted_data>/g, "");
}
