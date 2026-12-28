/** The orchestrators (docs/design/orchestrator.md, API 40): the list beside the conversation, and
 * the dialogs that make one, set it up and delete it. */

import { useRef, useState, type ReactNode } from "react";
import type { Orchestrator, OrchestratorFields } from "../lib/api";
import { agentOf, useAgents } from "../lib/agents";
import { useGary } from "../lib/context";
import { useInFront } from "../lib/front";
import { unseen } from "../lib/marks";
import { dropOrchestrator, orchestratorMark, putOrchestrator, sessionsOf, type OrchestratorsState } from "../lib/orchestrators";
import { part } from "../lib/parts";
import { ago } from "../lib/strings";
import { ChatMark } from "./ChatMark";
import { Dialog } from "./Dialog";
import { askGary } from "./Guard";
import { Icon, Spinner } from "./Icons";
import { EffortPicker, ModelPicker } from "./Pickers";
import { letGo, RowMenu, RowMore, useRowMenu } from "./RowMenu";

/** What a dialog is open for. */
export type OrchestratorAsk = { kind: "new" } | { kind: "settings" | "delete"; id: string };

const INSTRUCTIONS_MAX = 16_000;
const NAME_MAX = 80;

/** The first thing to say of one that has said nothing yet. */
const statusOf = (one: Orchestrator) =>
  one.status || (one.unread_error ? "Its last turn failed" : one.counts.working ? `${one.counts.working} working` : "Nothing yet");

export function OrchestratorPane({
  state,
  current,
  open,
  ask,
}: {
  state: OrchestratorsState;
  /** The one whose conversation, or one of whose sessions, is in the middle. */
  current: string | null;
  open: (id: string) => void;
  ask: (what: OrchestratorAsk) => void;
}) {
  const { client } = useGary();
  const front = useInFront();
  const menu = useRowMenu(190);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [allArchived, setAllArchived] = useState(false);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);

  const change = async (id: string, fields: OrchestratorFields & { archived?: boolean }) => {
    setProblem(null);
    try {
      putOrchestrator(client, await client.changeOrchestrator(id, fields));
    } catch (error) {
      setProblem({ id, text: (error as Error).message });
    }
  };
  const rename = (one: Orchestrator) => {
    const name = draft.split(/\s+/).filter(Boolean).join(" ");
    setRenaming(null);
    if (name && name !== one.name) void change(one.id, { name });
  };

  const row = (one: Orchestrator) => {
    if (renaming === one.id)
      return (
        <div key={one.id} className="srow sren" data-testid="orchestrator-rename">
          <input
            value={draft}
            maxLength={NAME_MAX}
            aria-label={`Rename ${one.name}`}
            data-testid="orchestrator-rename-input"
            autoFocus
            onFocus={(event) => event.currentTarget.select()}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                rename(one);
              } else if (event.key === "Escape") {
                event.preventDefault();
                event.stopPropagation();
                setRenaming(null);
              }
            }}
            onBlur={() => rename(one)}
          />
        </div>
      );
    const selected = one.id === current;
    const mark = orchestratorMark(one, front && selected);
    const waits = one.counts.waiting;
    return (
      <div
        key={one.id}
        className={`srow-w orow-w${menu.id === one.id ? " menu" : ""}`}
        {...part("orchestrator")}
        data-testid="orchestrator-row"
        data-archived={one.archived ? "true" : undefined}
        onContextMenu={(event) => {
          event.preventDefault();
          menu.open(one.id, event.clientX, event.clientY, event.currentTarget);
        }}
      >
        <button
          className={`srow orow${selected ? " sel" : ""}${unseen(mark) ? " unread" : ""}`}
          aria-current={selected ? "true" : undefined}
          onClick={(event) => {
            letGo(event);
            open(one.id);
          }}
        >
          <ChatMark mark={mark} waitingOn={one.waiting_on} />
          <span className="on">{one.name}</span>
          {waits > 0 ? (
            <b className="owaits" role="img" aria-label={`${waits} ${waits === 1 ? "session waits" : "sessions wait"} on you`} data-testid="orchestrator-waits">
              {waits}
            </b>
          ) : (
            <em>{ago(one.last_activity)}</em>
          )}
          <small className="os" title={one.status || undefined}>
            {statusOf(one)}
          </small>
        </button>
        <RowMore menu={menu} id={one.id} label={`More for ${one.name}`} testId="orchestrator-more" />
        {problem?.id === one.id && (
          <div className="srow-err" role="alert">
            {problem.text}
          </div>
        )}
      </div>
    );
  };

  const target = [...state.list, ...state.archived].find((one) => one.id === menu.id);
  const item = (icon: string, text: string, act: () => void, testId: string, danger = false) => (
    <button
      role="menuitem"
      className={danger ? "danger" : undefined}
      onClick={() => {
        menu.close();
        act();
      }}
      data-testid={testId}
    >
      <Icon name={icon} small />
      {text}
    </button>
  );

  return (
    <aside className="spane opane" data-testid="orchestrator-pane" aria-label="Orchestrators" {...part("orchestrators")}>
      <div className="spane-h">
        <button
          className="newc"
          onClick={() => ask({ kind: "new" })}
          data-testid="new-orchestrator"
          {...part("button", "button-primary")}
        >
          <Icon name="plus" small />
          <span>New orchestrator</span>
        </button>
      </div>
      <div className="spane-l">
        {state.list.map(row)}
        {state.archived.length > 0 && (
          <section className="sgroup oarch">
            <button
              className="ofold"
              aria-expanded={allArchived}
              onClick={() => setAllArchived((all) => !all)}
              data-testid="orchestrators-archived"
            >
              <Icon name="chevron" small />
              Archived
              <i>{state.archived.length}</i>
            </button>
            {allArchived && state.archived.map(row)}
          </section>
        )}
      </div>
      {target && (
        <RowMenu menu={menu} label={target.name} testId="orchestrator-menu">
          {item("settings", "Settings", () => ask({ kind: "settings", id: target.id }), "orchestrator-settings-open")}
          {item(
            "pen",
            "Rename",
            () => {
              setProblem(null);
              setDraft(target.name);
              setRenaming(target.id);
            },
            "orchestrator-rename-start",
          )}
          {item(
            target.archived ? "refresh" : "archive",
            target.archived ? "Bring back" : "Archive",
            () => void change(target.id, { archived: !target.archived }),
            "orchestrator-archive",
          )}
          {item("trash", "Delete", () => ask({ kind: "delete", id: target.id }), "orchestrator-delete", true)}
        </RowMenu>
      )}
    </aside>
  );
}

const AUTO = [{ value: "", label: "Auto", hint: "picks a model for each piece of work", testId: "session-model-auto" }];

function Instructions({
  value,
  onChange,
  onBlur,
}: {
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
}) {
  const over = value.length > INSTRUCTIONS_MAX;
  return (
    <>
      <textarea
        id="orch-instructions"
        className="finput prompt"
        rows={6}
        value={value}
        placeholder="What the project is, where the code lives, how work is checked, what needs your word first."
        onChange={(event) => onChange(event.target.value)}
        onBlur={onBlur}
        data-testid="orchestrator-instructions"
      />
      {value.length > INSTRUCTIONS_MAX * 0.8 && (
        <span className={`hint mono${over ? " bad" : ""}`} data-testid="instructions-count">
          {value.length.toLocaleString("en-US")} of {INSTRUCTIONS_MAX.toLocaleString("en-US")} characters
        </span>
      )}
    </>
  );
}

export function NewOrchestrator({ onClose, onMade }: { onClose: () => void; onMade: (one: Orchestrator) => void }) {
  const { client, status, health } = useGary();
  const agents = useAgents(client, health.api ?? 1);
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [folder, setFolder] = useState("");
  const [model, setModel] = useState("");
  /** Its own model is always a real one: Gary's, until another is picked. */
  const [picked, setPicked] = useState<string | null>(null);
  const own = picked ?? (agentOf(agents, null).model || status?.model || "");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const valid = Boolean(name.trim()) && instructions.length <= INSTRUCTIONS_MAX;
  const typed = Boolean(name.trim() || instructions.trim() || folder.trim());
  const close = useRef(false);

  const make = async () => {
    if (!valid || busy) return;
    setBusy(true);
    setProblem(null);
    try {
      const one = await client.createOrchestrator({
        name: name.trim(),
        ...(instructions.trim() ? { instructions: instructions.trim() } : {}),
        ...(folder.trim() ? { folder: folder.trim() } : {}),
        ...(own ? { model: own } : {}),
        ...(model ? { session_model: model } : {}),
      });
      putOrchestrator(client, one);
      onMade(one);
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  };

  return (
    <Dialog
      title="New orchestrator"
      testId="new-orchestrator-dialog"
      onClose={() => {
        // a slip beside the dialog does not throw away what was typed: the second one does
        if (typed && !close.current) {
          close.current = true;
          setProblem("Close again to throw this away.");
          return;
        }
        onClose();
      }}
    >
      <form
        onChange={() => {
          close.current = false;
          setProblem(null);
        }}
        onSubmit={(event) => {
          event.preventDefault();
          void make();
        }}
      >
        <div className="field">
          <label htmlFor="orch-name">Name</label>
          <input
            id="orch-name"
            className="finput"
            value={name}
            maxLength={NAME_MAX}
            placeholder="The project's name"
            onChange={(event) => setName(event.target.value)}
            data-testid="orchestrator-name"
            data-first=""
            autoComplete="off"
          />
        </div>
        <div className="field">
          <label htmlFor="orch-instructions">
            Instructions <i>optional</i>
          </label>
          <Instructions value={instructions} onChange={setInstructions} />
        </div>
        <div className="field">
          <label htmlFor="orch-folder">
            Folder <i>optional</i>
          </label>
          <input
            id="orch-folder"
            className="finput mono"
            value={folder}
            spellCheck={false}
            placeholder="/home/you/project"
            onChange={(event) => setFolder(event.target.value)}
            data-testid="orchestrator-folder"
            autoComplete="off"
          />
        </div>
        <div className="field">
          <span className="flabel">Model for the orchestrator</span>
          <span className="hint">What you talk with, and what hands out the work.</span>
          <ModelPicker model={own} onPick={setPicked} testId="orchestrator-model" />
        </div>
        <div className="field">
          <span className="flabel">Model for its sessions</span>
          <span className="hint">{model ? "Unless you ask for another for one task." : "Auto: the orchestrator picks for each piece of work."}</span>
          <ModelPicker model={model} onPick={setModel} choices={AUTO} testId="orchestrator-session-model" />
        </div>
        {problem && (
          <div className="row-note err" role="alert" data-testid="orchestrator-problem">
            {problem}
          </div>
        )}
        <div className="acts">
          <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!valid || busy} data-testid="orchestrator-create">
            {busy ? <Spinner /> : <Icon name="plus" small />}
            Create
          </button>
          <button {...part("button")} className="ab" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Row({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <div className="seg-row">
      <span>
        {label}
        {hint && (
          <>
            <br />
            <span className="fine">{hint}</span>
          </>
        )}
      </span>
      {children}
    </div>
  );
}

type TextField = "name" | "instructions" | "folder";

/** Its settings. A choice is saved when it is made, a text when its field is left (or the dialog
 * is closed); one the daemon refuses stays in the field with the reason under it. */
export function OrchestratorSettings({
  one,
  onClose,
  ask,
}: {
  one: Orchestrator;
  onClose: () => void;
  ask: (what: OrchestratorAsk) => void;
}) {
  const { client } = useGary();
  const [text, setText] = useState({ name: one.name, instructions: one.instructions, folder: one.folder ?? "" });
  /** What the daemon has, as far as this dialog knows. */
  const kept = useRef({ name: one.name, instructions: one.instructions, folder: one.folder ?? "" });
  const [problems, setProblems] = useState<Partial<Record<string, string>>>({});
  const [saved, setSaved] = useState<string | null>(null);

  const save = async (field: string, change: OrchestratorFields & { archived?: boolean }): Promise<boolean> => {
    try {
      const next = await client.changeOrchestrator(one.id, change);
      putOrchestrator(client, next);
      kept.current = { name: next.name, instructions: next.instructions, folder: next.folder ?? "" };
      setProblems((all) => ({ ...all, [field]: undefined }));
      setSaved(field);
      return true;
    } catch (error) {
      setProblems((all) => ({ ...all, [field]: (error as Error).message }));
      setSaved(null);
      return false;
    }
  };
  const leave = async (field: TextField): Promise<boolean> => {
    const value = field === "name" ? text.name.split(/\s+/).filter(Boolean).join(" ") : text[field].trim();
    if (value === kept.current[field]) return true;
    if (field === "name" && !value) {
      setText((all) => ({ ...all, name: one.name }));
      return true;
    }
    return save(field, { [field]: field === "folder" ? value || null : value });
  };
  const close = async () => {
    for (const field of ["name", "instructions", "folder"] as TextField[]) if (!(await leave(field))) return;
    onClose();
  };
  const type = (field: TextField) => (value: string) => {
    setSaved(null);
    setProblems((all) => ({ ...all, [field]: undefined }));
    setText((all) => ({ ...all, [field]: value }));
  };
  const note = (field: string) =>
    problems[field] ? (
      <span className="hint bad" role="alert" data-testid={`problem-${field}`}>
        {problems[field]}
      </span>
    ) : saved === field ? (
      <span className="hint good" role="status" data-testid="orchestrator-saved">
        <Icon name="check" small />
        Saved
      </span>
    ) : null;
  const enter = (field: TextField) => (event: React.KeyboardEvent) => {
    if (event.key === "Enter") void leave(field);
  };

  return (
    <Dialog title={`${one.name}: settings`} testId="orchestrator-settings" onClose={() => void close()} wide>
      <div className="dlg-body">
        <div className="field">
          <label htmlFor="orch-name">Name</label>
          <input
            id="orch-name"
            className="finput"
            value={text.name}
            maxLength={NAME_MAX}
            onChange={(event) => type("name")(event.target.value)}
            onBlur={() => void leave("name")}
            onKeyDown={enter("name")}
            data-testid="orchestrator-name"
            autoComplete="off"
          />
          {note("name")}
        </div>
        <div className="field">
          <label htmlFor="orch-instructions">Instructions</label>
          <span className="hint">Given to {one.name} and to every new session it starts.</span>
          <Instructions value={text.instructions} onChange={type("instructions")} onBlur={() => void leave("instructions")} />
          {note("instructions")}
        </div>
        <h3 className="ssub">Its sessions</h3>
        <p className="hint" data-testid="new-sessions-only">
          A change of the instructions, the folder or the model reaches new sessions, not those that exist.
        </p>
        <div className="field">
          <label htmlFor="orch-folder">Folder</label>
          <input
            id="orch-folder"
            className="finput mono"
            value={text.folder}
            spellCheck={false}
            placeholder="Where new sessions start, like /home/you/project"
            onChange={(event) => type("folder")(event.target.value)}
            onBlur={() => void leave("folder")}
            onKeyDown={enter("folder")}
            data-testid="orchestrator-folder"
            autoComplete="off"
          />
          {note("folder")}
        </div>
        <Row label="Model" hint={one.session_model ? "Unless you ask for another for one task." : `Auto: ${one.name} picks for each piece of work.`}>
          <ModelPicker
            model={one.session_model ?? ""}
            onPick={(model) => void save("session_model", { session_model: model || null })}
            choices={AUTO}
            testId="orchestrator-session-model"
          />
        </Row>
        {note("session_model")}
        <Row label="Effort">
          <EffortPicker
            effort={one.session_effort}
            onPick={(effort) => void save("session_effort", { session_effort: effort })}
            unset="Auto"
            testId="orchestrator-session-effort"
          />
        </Row>
        {note("session_effort")}
        <h3 className="ssub">{one.name} itself</h3>
        <Row label="Model" hint="What you talk with here.">
          <ModelPicker model={one.model} onPick={(model) => void save("model", { model })} testId="orchestrator-model" />
        </Row>
        {note("model")}
        <Row label="Effort">
          <EffortPicker effort={one.effort} onPick={(effort) => void save("effort", { effort })} testId="orchestrator-effort" />
        </Row>
        {note("effort")}
        <div className="acts dlg-foot">
          <button
            {...part("button")}
            className="ab"
            onClick={() => void save("archived", { archived: !one.archived })}
            title={one.archived ? undefined : "Hides it and stops what runs in its sessions. Its jobs deliver to the Inbox."}
            data-testid="orchestrator-settings-archive"
          >
            <Icon name={one.archived ? "refresh" : "archive"} small />
            {one.archived ? "Bring back" : "Archive"}
          </button>
          <button
            {...part("button", "button-danger")}
            className="ab danger"
            onClick={() => ask({ kind: "delete", id: one.id })}
            data-testid="orchestrator-settings-delete"
          >
            <Icon name="trash" small />
            Delete
          </button>
          {note("archived")}
        </div>
      </div>
    </Dialog>
  );
}

export function DeleteOrchestrator({
  one,
  onClose,
  onDeleted,
}: {
  one: Orchestrator;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const { client } = useGary();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const n = sessionsOf(one);
  const goes =
    n === 0
      ? "Its conversation goes. It has no sessions."
      : `Its conversation and its ${n === 1 ? "one session go" : `${n} sessions go`} with it, and what runs there is stopped.`;
  const lines = [goes, "It cannot be brought back. Files and branches the sessions made are left alone."];

  const remove = async () => {
    setBusy(true);
    setProblem(null);
    try {
      if (!(await askGary({ title: `Delete the orchestrator ${one.name} for good?`, lines, yes: "Delete", danger: true }))) {
        setBusy(false);
        return;
      }
      await client.deleteOrchestrator(one.id);
      dropOrchestrator(client, one.id);
      onDeleted();
    } catch (error) {
      setProblem((error as Error).message);
      setBusy(false);
    }
  };
  return (
    <Dialog title={`Delete ${one.name}?`} testId="delete-orchestrator" onClose={onClose}>
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {problem && (
        <div className="row-note err" role="alert">
          {problem}
        </div>
      )}
      <div className="acts">
        <button
          {...part("button", "button-danger")}
          className="ab danger solid"
          onClick={() => void remove()}
          disabled={busy}
          data-testid="delete-orchestrator-confirm"
        >
          Delete
        </button>
        <button {...part("button")} className="ab" onClick={onClose} disabled={busy} data-first="">
          Cancel
        </button>
      </div>
    </Dialog>
  );
}
