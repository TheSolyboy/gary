/**
 * The window of PC control: what Gary asks for on this PC, and the rules for what he may do
 * without asking. It has a look of its own that no theme reaches, and everything Gary wrote is
 * shown as plain text.
 */

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { HoldButton } from "../components/HoldButton";
import {
  MODES,
  SYSTEM_NAMES,
  howLabel,
  minutesLeft,
  questionTitle,
  rememberLabel,
  stateLine,
  toolLabel,
  type Mode,
  type Question,
  type Rules,
  type Shell,
  type View,
} from "./model";

/** A question that just came up takes no answer yet: the click may have been meant for something
 * else. */
export const SETTLE_MS = 800;

export function PcWindow({ shell }: { shell: Shell }) {
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    shell.view().then(setView, (why: unknown) => setError(String(why)));
  }, [shell]);

  useEffect(() => {
    let stop: (() => void) | null = null;
    let over = false;
    void shell.listen(load).then((off) => {
      if (over) off();
      else stop = off;
      load(); // after listening, so nothing falls between the two
    });
    return () => {
      over = true;
      stop?.();
    };
  }, [shell, load]);

  const act = useCallback(
    (work: Promise<void>) => {
      setError("");
      work.catch((why: unknown) => setError(String(why))).finally(load);
    },
    [load],
  );

  if (!view) return <main>{error && <p className="error" role="alert">{error}</p>}</main>;
  const paired = view.link.state !== "unpaired";
  return (
    <main>
      <header>
        <div>
          <h1>Gary on this PC</h1>
          <p data-testid="state" data-state={view.link.state}>
            <i className={`dot ${view.link.state}`} aria-hidden="true" />
            {stateLine(view)}
          </p>
        </div>
        {paired && (
          <Toggle label="PC control" on={view.on} onChange={(on) => act(shell.on(on))} />
        )}
      </header>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}

      {paired && view.mode === "skip" && (
        <section className="skipped" role="status" data-testid="skipped">
          <h2>Permissions are skipped</h2>
          <p>
            {view.on
              ? "Gary can do anything you can on this PC, and nothing is asked about."
              : "PC control is off. When it is on, nothing is asked about."}
          </p>
          <button onClick={() => act(shell.mode("ask"))}>Go back to asking</button>
        </section>
      )}

      {!paired && <Pair view={view} onPair={(name) => act(shell.pair(name))} />}
      {view.link.state === "pairing" && (
        <section>
          <h2>Pair with Gary</h2>
          <p>In the Gary app, open Settings, then PCs, and type this code within ten minutes.</p>
          <p className="code" data-testid="code">
            {view.link.code.slice(0, 3)} {view.link.code.slice(3)}
          </p>
        </section>
      )}

      {view.questions.map((question) => (
        <Ask
          key={question.id}
          question={question}
          onAnswer={(yes, always) => act(shell.answer(question.id, yes, always))}
        />
      ))}

      {view.running.length > 0 && (
        <section data-testid="running">
          <h2>Running now</h2>
          <ul>
            {view.running.map((item, index) => (
              <li key={index}>
                <span className="mono">{item.what}</span>
              </li>
            ))}
          </ul>
          <button onClick={() => act(shell.stop())}>Stop everything</button>
        </section>
      )}

      {paired && view.link.state !== "pairing" && <ModeSection mode={view.mode} onMode={(mode) => act(shell.mode(mode))} />}

      <RulesSection view={view} shell={shell} onSave={(rules) => act(shell.rules(rules))} onError={setError} />

      <section>
        <h2>What he did here</h2>
        {view.log.length === 0 && <p>Nothing yet.</p>}
        <ul className="log" data-testid="log">
          {view.log.map((entry, index) => (
            <li key={index}>
              <time>{new Date(entry.at * 1000).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" })}</time>
              <span className="mono">
                {toolLabel(entry.tool)} {entry.what}
              </span>
              <span className="how">
                {howLabel(entry)}
                {entry.chat && `, in "${entry.chat}"`}
              </span>
            </li>
          ))}
        </ul>
      </section>

      {paired && (
        <section>
          <h2>Unpair</h2>
          <p>
            This PC is paired with the Gary at <span className="mono">{view.server}</span>. Unpairing keeps the
            lists and sets the mode back to Ask.
          </p>
          <button onClick={() => act(shell.unpair())}>Unpair this PC</button>
        </section>
      )}
    </main>
  );
}

function Toggle({ label, on, onChange }: { label: string; on: boolean; onChange: (on: boolean) => void }) {
  return (
    <button className="toggle" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)}>
      <i aria-hidden="true" />
    </button>
  );
}

function Pair({ view, onPair }: { view: View; onPair: (name: string) => void }) {
  const [name, setName] = useState<string>(view.computer?.slice(0, 40) || SYSTEM_NAMES[view.system]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onPair(name);
  };
  return (
    <section>
      <h2>Let Gary use this PC</h2>
      <p>
        Once paired, Gary can run commands here and read and write files, as you. What is on the lists below runs
        without asking. Everything else is asked about in this window, and nothing happens until you say yes. Once it
        is paired you can choose here to be asked less.
      </p>
      {view.gary ? (
        <form onSubmit={submit}>
          <p>
            It pairs with the Gary this app is connected to: <span className="mono">{view.gary}</span>
          </p>
          <label>
            What he calls this PC
            <input value={name} maxLength={40} onChange={(event) => setName(event.target.value)} />
          </label>
          <button className="main" type="submit">
            Pair this PC
          </button>
        </form>
      ) : (
        <p>Connect the app to Gary first.</p>
      )}
      {!view.tray && (
        <p>This system has no place for a tray icon, so the app must stay open for Gary to reach this PC.</p>
      )}
    </section>
  );
}

function Ask({ question, onAnswer }: { question: Question; onAnswer: (yes: boolean, always: boolean) => void }) {
  const [always, setAlways] = useState(false);
  const [now, setNow] = useState(Date.now());
  const shown = useRef(performance.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const settled = () => (performance.now() - shown.current < SETTLE_MS ? "it just came up" : null);
  return (
    <section className="ask" data-testid="question" aria-label={questionTitle(question)}>
      <h2>{questionTitle(question)}</h2>
      <pre className="what">{question.what}</pre>
      {question.folder && (
        <p>
          In <span className="mono">{question.folder}</span>
        </p>
      )}
      {question.content !== null && (
        <>
          <pre className="content">{question.content}</pre>
          <p>{question.bytes} bytes in all.</p>
        </>
      )}
      <p>
        He has to ask because {question.why}.{question.chat && ` The chat is "${question.chat}".`}
      </p>
      {question.remember && (
        <label className="check">
          <input type="checkbox" checked={always} onChange={(event) => setAlways(event.target.checked)} />
          {rememberLabel(question.remember)}
        </label>
      )}
      {question.here && <p>Only this window can answer it.</p>}
      <div className="buttons">
        <button onClick={() => !settled() && onAnswer(false, false)}>No</button>
        <HoldButton label="Hold to allow" doneLabel="Allowed" accept={settled} onDone={() => onAnswer(true, always)} testId="allow" />
        <span>{minutesLeft(question.until, now)}</span>
      </div>
    </section>
  );
}

function ModeSection({ mode, onMode }: { mode: Mode; onMode: (mode: Mode) => void }) {
  // skipping everything takes a second, slower step
  const [warned, setWarned] = useState(false);
  const pick = (next: Mode) => {
    setWarned(next === "skip" && mode !== "skip");
    if (next !== "skip" && next !== mode) onMode(next);
  };
  const shown = warned && mode !== "skip" ? "skip" : mode;
  return (
    <section data-testid="mode">
      <h2 id="mode-title">Permissions</h2>
      <div role="radiogroup" aria-labelledby="mode-title">
        {MODES.map((item) => (
          <label key={item.mode} className="mode">
            <input type="radio" name="mode" checked={shown === item.mode} onChange={() => pick(item.mode)} />
            <span>
              <strong>{item.name}</strong>
              {item.text}
            </span>
          </label>
        ))}
      </div>
      {shown === "skip" && mode !== "skip" && (
        <div className="warn" role="alert" data-testid="skip-warning">
          <p>
            Gary will be able to read your passwords and keys, delete everything and change his own permissions here, without
            a question. So will anyone who talks him into something, on a web page or in a file, and anyone who gets into your
            Gary server. It stays on until you turn it off.
          </p>
          <div className="buttons">
            <button onClick={() => setWarned(false)}>Cancel</button>
            <HoldButton label="Hold to skip permissions" doneLabel="Skipped" onDone={() => onMode("skip")} testId="skip" />
          </div>
        </div>
      )}
    </section>
  );
}

function RulesSection({
  view,
  shell,
  onSave,
  onError,
}: {
  view: View;
  shell: Shell;
  onSave: (rules: Rules) => void;
  onError: (why: string) => void;
}) {
  const [command, setCommand] = useState("");
  const { rules } = view;
  const save = (change: Partial<Rules>) => onSave({ ...rules, ...change });
  const addFolder = () => {
    shell.pickFolder().then(
      (path) => {
        if (path && !rules.folders.some((folder) => folder.path === path)) {
          save({ folders: [...rules.folders, { path, write: false }] });
        }
      },
      (why: unknown) => onError(String(why)),
    );
  };
  const addCommand = (event: FormEvent) => {
    event.preventDefault();
    if (!command.trim()) return;
    save({ commands: [...rules.commands, command.trim()] });
    setCommand("");
  };
  return (
    <section data-testid="rules">
      <h2>What he may do without asking</h2>
      {view.mode !== "ask" && (
        <p>{view.mode === "auto" ? "In Auto, what is on these lists is never asked about." : "These do not matter while permissions are skipped."}</p>
      )}
      <h3>Folders</h3>
      <p>
        He reads files in these folders, and writes in them where you allow it.
        {view.mode !== "skip" && " Files that look like keys or passwords are asked about all the same."}
      </p>
      <ul>
        {rules.folders.map((folder) => (
          <li key={folder.path}>
            <span className="mono">{folder.path}</span>
            <label className="check">
              <input
                type="checkbox"
                checked={folder.write}
                onChange={(event) =>
                  save({
                    folders: rules.folders.map((f) => (f.path === folder.path ? { ...f, write: event.target.checked } : f)),
                  })
                }
              />
              write too
            </label>
            <button
              aria-label={`Remove ${folder.path}`}
              onClick={() => save({ folders: rules.folders.filter((f) => f.path !== folder.path) })}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
      <button onClick={addFolder}>Add a folder</button>

      <h3>Commands</h3>
      <p>
        These run in your home folder and in the folders above. Write a command word for word, such as{" "}
        <span className="mono">git status</span>, or end it with a star for anything after it, such as{" "}
        <span className="mono">git log *</span>. A program that runs what is in a project, such as npm or make, can do
        anything you can.
      </p>
      <ul>
        {rules.commands.map((entry) => (
          <li key={entry}>
            <span className="mono">{entry}</span>
            <button aria-label={`Remove ${entry}`} onClick={() => save({ commands: rules.commands.filter((c) => c !== entry) })}>
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={addCommand}>
        <input
          className="mono"
          aria-label="A command he may run"
          value={command}
          spellCheck={false}
          onChange={(event) => setCommand(event.target.value)}
        />
        <button type="submit">Add</button>
      </form>

      <h3>Answers from your other apps</h3>
      <div className="row">
        <p>
          {rules.remote_answers
            ? "A yes in the Gary app on your phone or in a browser counts here too, except about Gary's own settings on this PC. Whoever has Gary's token can then say yes."
            : "Only this window can say yes."}
        </p>
        <Toggle label="Answers from your other apps" on={rules.remote_answers} onChange={(on) => save({ remote_answers: on })} />
      </div>
    </section>
  );
}
