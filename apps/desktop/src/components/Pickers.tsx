/** Pickers for model and reasoning effort, like /model and /effort in the terminal. */

import type { QuiffState } from "../lib/quiff";
import {
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import type { Agent, MemoryBank, Models, Orchestrator } from "../lib/api";
import { GARY_COLOUR } from "../lib/quiff";
import { useGary } from "../lib/context";
import { useDismiss } from "../lib/hooks";
import { modelLabel, providerLabel } from "../lib/strings";
import { Icon } from "./Icons";
import { Quiff } from "./Quiff";
import { part } from "../lib/parts";

const IDLE: QuiffState[] = ["idle"];

let cached: Promise<Models> | null = null;

/** Forget the model list, after a change to the providers (Settings). */
export function forgetModels(): void {
  cached = null;
}

function loadModels(load: () => Promise<Models>): Promise<Models> {
  if (!cached) {
    cached = Promise.resolve().then(load).catch((error) => {
      cached = null;
      throw error;
    });
  }
  return cached;
}

/** Who runs a "provider/model", and how that is paid for when the daemon has said so. */
function runsOn(model: string, models: Models | null): string {
  const owner = model.split("/")[0];
  return providerLabel(owner, models?.providers?.find((g) => g.name === owner)?.access);
}

/** The same, beside a model's name outside a picker (the fallback list). */
export function RunsOn({ model }: { model: string }) {
  const { client } = useGary();
  const [models, setModels] = useState<Models | null>(null);
  useEffect(() => {
    let gone = false;
    loadModels(() => client.models()).then((all) => !gone && setModels(all), () => {});
    return () => {
      gone = true;
    };
  }, [client]);
  return <small className="fine">{runsOn(model, models)}</small>;
}

/**
 * A menu drawn in a portal on top of everything, placed by its button. Inside a glass panel a
 * plain absolute menu is trapped in the panel's stacking context (backdrop-filter makes one), so
 * cards further down the page were drawn over it.
 */
function Popover({
  anchor,
  panel,
  up,
  minWidth = 260,
  children,
}: {
  anchor: RefObject<HTMLElement | null>;
  panel: RefObject<HTMLDivElement | null>;
  up?: boolean;
  minWidth?: number;
  children: ReactNode;
}) {
  const [place, setPlace] = useState<{
    left: number;
    top?: number;
    bottom?: number;
    maxHeight: number;
  } | null>(null);
  useLayoutEffect(() => {
    const update = () => {
      const button = anchor.current?.getBoundingClientRect();
      if (!button) return;
      const gap = 6;
      const margin = 8;
      const below = window.innerHeight - button.bottom - gap - margin;
      const above = button.top - gap - margin;
      const width = Math.max(minWidth, panel.current?.offsetWidth ?? minWidth);
      const left = Math.min(
        Math.max(margin, button.left),
        window.innerWidth - width - margin,
      );
      const goUp = up
        ? above > 160 || above > below
        : below < 220 && above > below;
      setPlace(
        goUp
          ? {
              left,
              bottom: window.innerHeight - button.top + gap,
              maxHeight: Math.min(380, above),
            }
          : { left, top: button.bottom + gap, maxHeight: Math.min(380, below) },
      );
    };
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    // what is in the menu arrives after it opens (the models) and makes it wider: place it again
    const grown = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    if (panel.current) grown?.observe(panel.current);
    return () => {
      grown?.disconnect();
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [anchor, panel, up, minWidth]);
  return createPortal(
    <div
      ref={panel}
      className="pop floating"
      {...part("menu")}
      role="menu"
      style={{
        minWidth,
        visibility: place ? "visible" : "hidden",
        left: place?.left ?? 0,
        top: place?.top,
        bottom: place?.bottom,
        maxHeight: place?.maxHeight,
      }}
    >
      {children}
    </div>,
    document.body,
  );
}

export function ModelPicker({
  model,
  onPick,
  className = "pill",
  up,
  label,
  unset,
  choices,
  compact,
  testId = "model-picker",
}: {
  model: string;
  onPick: (model: string) => void;
  className?: string;
  up?: boolean;
  /** Text on the button instead of the model's name ("Add a model"). */
  label?: string;
  /** Adds a first choice that means no model of its own ("Same as the chat"); picking it calls
   * `onPick("")`, and an empty `model` shows this text on the button. */
  unset?: string;
  /** Choices before the models that are not a model ("Automatic", "Same as the chat"): picking
   * one calls `onPick(value)`; a `model` equal to a value shows its label on the button. */
  choices?: { value: string; label: string; hint?: string; testId?: string }[];
  /** A small button beside a message: it names the model alone, not who runs it. */
  compact?: boolean;
  testId?: string;
}) {
  const { client } = useGary();
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState<Models | null>(null);
  const [error, setError] = useState<string | null>(null);
  const close = useCallback(() => setOpen(false), []);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss(open, close, panel);

  // the same model can come from two providers, one of them paid for by the answer: a setting
  // says which one it is on
  const chosen = !label && model.includes("/") && !choices?.some((c) => c.value === model);
  const runs = chosen ? runsOn(model, models) : "";
  useEffect(() => {
    if (!chosen || compact || models) return;
    let gone = false;
    loadModels(() => client.models()).then((all) => !gone && setModels(all), () => {});
    return () => {
      gone = true;
    };
  }, [chosen, compact, models, client]);

  const toggle = () => {
    setOpen(!open);
    if (!models) {
      loadModels(() => client.models())
        .then(setModels)
        .catch((e: Error) => setError(e.message));
    }
  };

  return (
    <div className="pop-wrap" ref={ref}>
      <button
        className={className}
        {...part("picker")}
        onClick={toggle}
        title={model || unset}
        data-testid={testId}
      >
        <i className="cd o" />
        <span className="mp-name">
          {label ?? choices?.find((c) => c.value === model)?.label ?? (model || !unset ? modelLabel(model) : unset)}
          {runs && !compact && <small className="fine">{runs}</small>}
        </span>
      </button>
      {open && (
        <Popover anchor={ref} panel={panel} up={up}>
          {!models && !error && (
            <div className="none">Asking the providers…</div>
          )}
          {error && <div className="none">{error}</div>}
          {choices?.map((choice) => (
            <button
              key={`choice:${choice.value}`}
              className={`choice${model === choice.value ? " cur" : ""}`}
              onClick={() => {
                setOpen(false);
                if (model !== choice.value) onPick(choice.value);
              }}
              data-testid={choice.testId}
              title={choice.hint}
            >
              <span>
                {choice.label}
                {choice.hint && <small className="fine"> {choice.hint}</small>}
              </span>
              {model === choice.value && <em>current</em>}
            </button>
          ))}
          {unset && (
            <button
              className={model === "" ? "cur" : ""}
              onClick={() => {
                setOpen(false);
                if (model !== "") onPick("");
              }}
              data-testid={`${testId}-unset`}
            >
              <span>{unset}</span>
              {model === "" && <em>current</em>}
            </button>
          )}
          {models?.providers.map((group) => (
            <div key={group.name}>
              <h4>{providerLabel(group.name, group.access)}</h4>
              {group.models.map((name) => {
                const spec = `${group.name}/${name}`;
                const current = spec === model;
                return (
                  <button
                    key={spec}
                    className={current ? "cur" : ""}
                    onClick={() => {
                      setOpen(false);
                      if (!current) onPick(spec);
                    }}
                  >
                    <span className="mono">{name}</span>
                    {current && <em>current</em>}
                  </button>
                );
              })}
            </div>
          ))}
        </Popover>
      )}
    </div>
  );
}

export function EffortPicker({
  effort,
  onPick,
  className = "pill",
  up,
  unset,
  testId = "effort-picker",
}: {
  effort: string | null;
  onPick: (effort: string | null) => void;
  className?: string;
  up?: boolean;
  /** What no effort of its own is called ("Same as the chat"), instead of "Default (...)". */
  unset?: string;
  testId?: string;
}) {
  const { client } = useGary();
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState<Models | null>(null);
  const close = useCallback(() => setOpen(false), []);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss(open, close, panel);
  const toggle = () => {
    setOpen(!open);
    if (!models) loadModels(() => client.models()).then(setModels, () => {});
  };
  const levels = models?.efforts ?? ["low", "medium", "high", "xhigh", "max"];
  const fallback = models?.default_effort;
  return (
    <div className="pop-wrap" ref={ref}>
      <button
        className={className}
        {...part("picker")}
        onClick={toggle}
        data-testid={testId}
        title="Reasoning effort"
      >
        <Icon name="bolt" small />
        {effort ?? unset ?? "default effort"}
      </button>
      {open && (
        <Popover anchor={ref} panel={panel} minWidth={200} up={up}>
          <h4>Reasoning effort</h4>
          <button
            className={effort === null ? "cur" : ""}
            onClick={() => {
              setOpen(false);
              if (effort !== null) onPick(null);
            }}
            data-testid={`${testId}-unset`}
          >
            <span>
              {unset ?? `Default${fallback ? ` (${fallback})` : " (the model's own)"}`}
            </span>
            {effort === null && <em>current</em>}
          </button>
          {levels.map((level) => (
            <button
              key={level}
              className={level === effort ? "cur" : ""}
              onClick={() => {
                setOpen(false);
                if (level !== effort) onPick(level);
              }}
            >
              <span className="mono">{level}</span>
              {level === effort && <em>current</em>}
            </button>
          ))}
        </Popover>
      )}
    </div>
  );
}

/** Which memory bank to look at: each agent may have its own. Named after the agents using it,
 * with the first one's Quiff. */
export function BankPicker({
  banks,
  chosen,
  agents,
  onPick,
  onManage,
}: {
  banks: MemoryBank[];
  chosen: string | null;
  agents: Agent[];
  onPick: (bank: string) => void;
  /** Settings > Agents, where an agent gets a bank of its own. */
  onManage?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss(open, close, panel);
  const byId = new Map(agents.map((a) => [a.id, a]));
  const label = (bank: MemoryBank) => {
    const names = bank.agents.map(
      (id) => byId.get(id)?.name ?? (id === "gary" ? "Gary" : id),
    );
    return names.length ? names.join(", ") : bank.bank;
  };
  const colour = (bank: MemoryBank) =>
    byId.get(bank.agents[0] ?? "gary")?.colour ?? GARY_COLOUR;
  // the bank's own name only when it says something the agents' names do not ("Gary gary" did not)
  const extra = (bank: MemoryBank) =>
    bank.bank.toLowerCase() === label(bank).toLowerCase() ? null : (
      <small className="mono">{bank.bank}</small>
    );
  const current = banks.find((b) => b.bank === chosen) ?? banks[0];
  if (!current) return null;
  return (
    <div className="pop-wrap" ref={ref}>
      <button
        className="pill sm agent-pill bank-pill"
        onClick={() => setOpen(!open)}
        data-testid="bank-picker"
        title="Whose memory to show"
      >
        <Quiff
          state="idle"
          size="full"
          scale={1}
          still
          states={IDLE}
          colour={colour(current)}
          title={label(current)}
        />
        {label(current)}
        {extra(current)}
      </button>
      {open && (
        <Popover anchor={ref} panel={panel} minWidth={260} up={false}>
          <h4>Memory bank</h4>
          {banks.map((b) => (
            <button
              key={b.bank}
              className={b.bank === current.bank ? "cur" : ""}
              onClick={() => {
                setOpen(false);
                if (b.bank !== current.bank) onPick(b.bank);
              }}
              data-bank={b.bank}
            >
              <span className="agent-opt">
                <Quiff
                  state="idle"
                  size="full"
                  scale={1}
                  still
                  states={IDLE}
                  colour={colour(b)}
                  title={label(b)}
                />
                {label(b)}
                {extra(b)}
              </span>
              {b.bank === current.bank && <em>showing</em>}
            </button>
          ))}
          {onManage && (
            <button
              className="pop-foot"
              onClick={() => {
                setOpen(false);
                onManage();
              }}
            >
              <span className="agent-opt mut">
                {banks.length > 1
                  ? "Change who uses which bank"
                  : "Give an agent a bank of its own"}
              </span>
            </button>
          )}
        </Popover>
      )}
    </div>
  );
}

/** Where Home's message goes: a new chat, or one of the orchestrators (API 40). */
export function DestinationPicker({
  list,
  to,
  onPick,
}: {
  list: Orchestrator[];
  /** Null: a new chat. */
  to: { id: string; name: string } | null;
  onPick: (to: { id: string; name: string } | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss(open, close, panel);
  const choice = (id: string | null, icon: string, name: string) => {
    const current = (to?.id ?? null) === id;
    return (
      <button
        key={id ?? "new"}
        className={current ? "cur" : ""}
        onClick={() => {
          setOpen(false);
          if (!current) onPick(id ? { id, name } : null);
        }}
        data-testid="destination"
        data-to={id ?? "new"}
      >
        <span className="agent-opt">
          <Icon name={icon} small />
          {name}
        </span>
        {current && <em>current</em>}
      </button>
    );
  };
  return (
    <div className="pop-wrap" ref={ref}>
      <button
        className="pc dest"
        {...part("picker")}
        onClick={() => setOpen(!open)}
        aria-label={`Send to: ${to?.name ?? "New chat"}`}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Where the message goes"
        data-testid="destination-picker"
      >
        <Icon name={to ? "lead" : "chat"} small />
        <span>{to?.name ?? "New chat"}</span>
        <Icon name="down" small className="mut" />
      </button>
      {open && (
        <Popover anchor={ref} panel={panel} minWidth={220} up={false}>
          <h4>Send to</h4>
          {choice(null, "chat", "New chat")}
          {list.map((one) => choice(one.id, "lead", one.name))}
        </Popover>
      )}
    </div>
  );
}

/** Which agent answers a new chat: Quiff in its colour, its name, and a menu of the others. */
export function AgentPicker({
  agents,
  agent,
  onPick,
  onManage,
  up = true,
  className = "pill sm agent-pill",
  face,
  note,
}: {
  agents: Agent[];
  agent: Agent;
  onPick: (agent: Agent) => void;
  /** Settings > Agents, to add one (shown under the list). */
  onManage?: () => void;
  up?: boolean;
  className?: string;
  /** Shown instead of the still Quiff, e.g. the live one in the composer. */
  face?: ReactNode;
  /** A line at the top of the list, e.g. that picking starts a new chat. */
  note?: string;
}) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const panel = useRef<HTMLDivElement>(null);
  const ref = useDismiss(open, close, panel);
  return (
    <div className="pop-wrap" ref={ref}>
      <button
        className={className}
        {...part("picker")}
        onClick={() => setOpen(!open)}
        data-testid="agent-picker"
        title="Which agent answers"
      >
        {face ?? (
          <Quiff
            state="idle"
            size="full"
            scale={1}
            still
            states={IDLE}
            colour={agent.colour}
            title={agent.name}
          />
        )}
        {agent.name}
      </button>
      {open && (
        <Popover anchor={ref} panel={panel} minWidth={220} up={up}>
          <h4>Agent</h4>
          {note && <p className="pop-note">{note}</p>}
          {agents.map((a) => (
            <button
              key={a.id}
              className={a.id === agent.id ? "cur" : ""}
              onClick={() => {
                setOpen(false);
                if (a.id !== agent.id) onPick(a);
              }}
              data-agent={a.id}
            >
              <span className="agent-opt">
                <Quiff
                  state="idle"
                  size="full"
                  scale={1}
                  still
                  states={IDLE}
                  colour={a.colour}
                  title={a.name}
                />
                {a.name}
                <small className="mono">{a.model.split("/").pop()}</small>
              </span>
              {a.id === agent.id && <em>current</em>}
            </button>
          ))}
          {onManage && (
            <button
              className="pop-foot"
              onClick={() => {
                setOpen(false);
                onManage();
              }}
              data-testid="agent-manage"
            >
              <span className="agent-opt mut">
                {agents.length > 1 ? "Manage agents" : "Add an agent"}
              </span>
            </button>
          )}
        </Popover>
      )}
    </div>
  );
}
