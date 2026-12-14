/**
 * Voice mode in a chat: it takes the composer's place and grows. The visualizer is the hero,
 * with the last thing he said and what Gary is saying as captions over it; the transcript stays
 * above, scrollable as always. An approval shows here, over the visualizer, and is answered here
 * by hand (never by voice).
 *
 * Tap the visualizer (or Space, or Esc) to stop Gary talking; while he is heard, a tap (or Space,
 * or Send now) sends what was heard so far; press and hold it (or hold Space) to talk in a noisy
 * room; Esc while listening, or End, leaves voice mode. The chat stays.
 */

import { useCallback, useEffect, useRef, type PointerEvent as ReactPointerEvent } from "react";
import type { ChildRow } from "../lib/transcript";
import { visualizerId } from "../lib/visualizers";
import { LOW_CREDITS, voice, useVoice } from "../lib/voice";
import { phaseLabel } from "../lib/voiceLoop";
import { goalLine, voiceModelChoices, whoLine, type WaitingApproval, type Who } from "../lib/voiceWho";
import { EffortPicker, ModelPicker } from "./Pickers";
import { modelLabel } from "../lib/strings";
import { usePref } from "../lib/prefs";
import type { VoiceUsage } from "../lib/api";
import { HoldButton } from "./HoldButton";
import { GuardStub, useCardInk } from "./Guard";
import { useLook } from "../lib/look";
import { Icon, Spinner } from "./Icons";
import { approvalWhy } from "./Transcript";
import { VoiceVisualizer } from "./VoiceVisualizer";
import { part } from "../lib/parts";

/** A press on the visualizer longer than this is push to talk; shorter is a tap. */
const HOLD_MS = 280;

const sample = () => voice.sample();

/** Bring a subagent's row in the transcript into view (the transcript has its own Open). */
function showInChat(child: ChildRow): void {
  const row = document.querySelector(`[data-child="${CSS.escape(child.id)}"]`);
  row?.scrollIntoView({ block: "center", behavior: "smooth" });
}

export function VoicePanel({
  approval,
  onAnswer,
  onSettings,
  usage,
  who,
  helpers,
  chatModel,
  pick,
}: {
  /** A command waiting for approval in this chat, the voice model's own or a subagent's. */
  approval: WaitingApproval | null;
  onAnswer: (id: string, approved: boolean) => void;
  /** Open Settings > Voice. */
  onSettings: () => void;
  /** The provider's credits this period, when known. */
  usage: VoiceUsage | null;
  /** Which model talks, and whether it may only read (API 28). */
  who: Who;
  /** The subagents that work for it now. */
  helpers: ChildRow[];
  /** The chat's own model: what a subagent runs on. */
  chatModel: string;
  /** The voice model and effort as Settings > Voice has them, changed right here (API 29). */
  pick?: { model: string; effort: string; onChange: (change: { model?: string; effort?: string }) => void };
}) {
  const state = useVoice();
  const [kind] = usePref("visualizer");
  const viz = visualizerId(kind);
  const pressed = useRef<number | null>(null);
  const holding = useRef(false);

  // the keyboard: Space stops him and, held, records; Esc stops him, or leaves when he is quiet
  useEffect(() => {
    const typing = (target: EventTarget | null) => {
      const el = target as HTMLElement | null;
      return Boolean(el?.closest?.("input, textarea, select, button, [contenteditable=''], [contenteditable='true'], .pop"));
    };
    let spaceTimer = 0;
    const down = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (document.querySelector(".pop, .palette-wrap")) return;
        event.preventDefault();
        const { phase } = voice.state;
        if (phase === "speaking" || phase === "thinking") voice.interrupt();
        else voice.close();
        return;
      }
      if (event.key !== " " || event.repeat || typing(event.target)) return;
      event.preventDefault();
      voice.interrupt();
      window.clearTimeout(spaceTimer);
      spaceTimer = window.setTimeout(() => {
        holding.current = true;
        voice.hold();
      }, HOLD_MS);
    };
    const up = (event: KeyboardEvent) => {
      if (event.key !== " ") return;
      window.clearTimeout(spaceTimer);
      if (holding.current) {
        holding.current = false;
        voice.release();
      } else if (!typing(event.target)) {
        // a tap of Space while he is heard sends what was heard
        voice.sendNow();
      }
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.clearTimeout(spaceTimer);
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, []);

  const press = useCallback((event: ReactPointerEvent<HTMLElement>) => {
    if (event.button !== 0) return;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    pressed.current = window.setTimeout(() => {
      pressed.current = null;
      holding.current = true;
      voice.hold();
    }, HOLD_MS);
  }, []);
  const lift = useCallback(() => {
    if (pressed.current !== null) {
      // a tap: send what was heard while he is heard, else stop Gary talking
      window.clearTimeout(pressed.current);
      pressed.current = null;
      if (voice.state.phase === "hearing") voice.sendNow();
      else voice.interrupt();
      return;
    }
    if (holding.current) {
      holding.current = false;
      voice.release();
    }
  }, []);

  const { phase, failure, note } = state;
  // while a theme's stylesheet is worn, the protected zone has the approval (components/Guard.tsx)
  const { sheetOn } = useLook();
  const ink = useCardInk();
  const low = usage && usage.limit > 0 && usage.left / usage.limit < LOW_CREDITS;
  const helping = helpers.length > 0;
  const hint =
    phase === "speaking" || phase === "thinking"
      ? "Tap, Space or Esc to stop him"
      : phase === "hearing" && !state.holding
        ? "Tap or Space sends it now"
        : phase === "listening" || phase === "hearing" || phase === "sending"
          ? "Hold to talk in a noisy room. Esc leaves"
          : "";
  const sendable = phase === "hearing" && !state.holding;

  return (
    <div
      className={`voice glass${approval ? " with-approval" : ""}`}
      data-testid="voice-panel"
      data-phase={phase}
      {...part("voice")}
    >
      {who.model && (
        <div className="vtop" data-testid="voice-who">
          {pick ? (
            <span className="vwho vpick-who">
              <Icon name="mic" small />
              <ModelPicker
                model={pick.model}
                label={modelLabel(who.model)}
                choices={voiceModelChoices(who.choice === "auto" && who.own ? who.model : undefined)}
                className="pill sm"
                up
                testId="voice-panel-model"
                onPick={(model) => pick.onChange({ model })}
              />
              <EffortPicker
                effort={pick.effort || null}
                unset={who.effort ? `${who.effort}, automatic` : "the chat's effort"}
                className="pill sm"
                up
                testId="voice-panel-effort"
                onPick={(effort) => pick.onChange({ effort: effort ?? "" })}
              />
              <span className="vtalks" data-testid="voice-model-why">
                {who.choice === "auto" && who.own ? "is talking, picked for speed" : who.own ? "is talking" : "is talking, the chat's own model"}
              </span>
            </span>
          ) : (
            <span className="vwho" title={who.own ? `Voice model ${who.model}; the chat's own is ${modelLabel(chatModel)}` : who.model}>
              <Icon name="mic" small />
              <b data-testid="voice-model">{whoLine(who)}</b>
              <span className="vtalks"> is talking{who.own ? "" : ", the chat's own model"}</span>
            </span>
          )}
          {who.known && (
            <span
              className={`chip ${who.readOnly ? "idle" : "run"} vmode`}
              data-testid="voice-mode"
              data-read-only={who.readOnly}
              title={
                who.readOnly
                  ? `Voice may only read. Anything that changes something goes to a subagent on ${modelLabel(chatModel)}, and you approve it here.`
                  : "Voice may do what a typed message may. Commands still ask you first."
              }
            >
              {who.readOnly ? "Reads only" : "May change things"}
            </span>
          )}
        </div>
      )}
      {helping && (
        <div className="vhelp" data-testid="voice-helpers" role="status">
          {helpers.map((child) => (
            <div className="vkid" key={child.id} data-testid="voice-helper" data-state={child.state}>
              <Spinner />
              <span className="vkn">
                <span className="vkt">
                  <b>A subagent is working</b>
                  <span className="vkm">
                    {" "}
                    on {modelLabel(child.model || chatModel)}: {goalLine(child.goal || child.name)}
                  </span>
                </span>
                <span className="vkd mono" data-testid="voice-helper-doing">
                  {child.doing || "starting"}
                </span>
              </span>
              <button {...part("button")} className="ab" onClick={() => showInChat(child)} data-testid="voice-helper-show">
                Show in chat
              </button>
            </div>
          ))}
        </div>
      )}
      {approval && sheetOn && <GuardStub what="approval" />}
      {approval && !sheetOn && (
        <div
          className={`approval vappr${ink ? ` ${ink.className}` : ""}`}
          style={ink?.style}
          data-ink-card={ink ? "" : undefined}
          data-testid="voice-approval"
        >
          <div className="why">
            <b>
              <Icon name="shield" small />
              Approve this {approval.name === "terminal" ? "command" : "action"}
              {approval.from ? ` from ${approval.from}` : ""}?
            </b>
            <span className="mono vcmd">{approval.summary}</span>
            <span>{approvalWhy(approval)}</span>
          </div>
          <button {...part("button", "button-danger")} className="ab danger" onClick={() => onAnswer(approval.id, false)} data-testid="voice-deny">
            Deny
          </button>
          <HoldButton onDone={() => onAnswer(approval.id, true)} testId="voice-approve" accept={ink?.accept} />
        </div>
      )}
      {failure ? (
        <div className="vfail" role="alert" data-testid="voice-failure" data-kind={failure.kind}>
          <Icon name="mic" />
          <p>{failure.message}</p>
          <div className="vacts">
            {failure.kind === "voice" && (
              <button {...part("button")} className="ab" onClick={onSettings} data-testid="voice-settings">
                Settings &gt; Voice
              </button>
            )}
            {failure.kind !== "insecure" && failure.kind !== "unsupported" && (
              <button {...part("button")} className="ab" onClick={() => voice.retry()} data-testid="voice-retry">
                Try again
              </button>
            )}
            <button {...part("button")} className="ab" onClick={() => voice.close()} data-testid="voice-end">
              End voice
            </button>
          </div>
        </div>
      ) : (
        <>
          <div
            className="vm-stage"
            role="button"
            tabIndex={-1}
            aria-label={phase === "speaking" ? "Stop Gary talking" : sendable ? "Send what I said now" : "Hold to talk"}
            onPointerDown={press}
            onPointerUp={lift}
            onPointerCancel={lift}
            onContextMenu={(e) => e.preventDefault()}
            data-testid="voice-stage"
          >
            <VoiceVisualizer kind={viz} phase={phase} sample={sample} />
            <div className="vcap" aria-live="polite">
              {state.heard && (
                <p className="vheard" data-testid="voice-heard">
                  {state.heard}
                </p>
              )}
              {state.saying && (
                <p className="vsay" data-testid="voice-saying">
                  {state.saying}
                </p>
              )}
            </div>
          </div>
          <div className="vm-bar">
            <span className="vstate" data-testid="voice-state">
              <i />
              {helping && phase === "thinking" ? "A subagent is working" : phaseLabel(state)}
            </span>
            {(note || low) && (
              <span className={`vnote${note?.kind === "speech-failed" || note?.kind === "hearing-failed" ? " err" : ""}`} data-testid="voice-note">
                {note?.message ?? `${usage!.left.toLocaleString("en-US")} of ${usage!.limit.toLocaleString("en-US")} characters left this period.`}
              </span>
            )}
            <span className="vhint">{hint}</span>
            {sendable && (
              <button {...part("button", "button-primary")} className="ab vsend" onClick={() => voice.sendNow()} data-testid="voice-send" title="Send what was heard (Space)">
                <Icon name="send" small />
                Send now
              </button>
            )}
            <button {...part("button")} className="ab" onClick={() => voice.close()} data-testid="voice-end" title="End voice mode (Esc)">
              <Icon name="x" small />
              End
            </button>
          </div>
        </>
      )}
    </div>
  );
}
