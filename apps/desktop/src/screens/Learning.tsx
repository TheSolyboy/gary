/**
 * Learning: what Gary learned and the log of every change, where the person corrects it. The
 * rules in the prompt can be edited, retired and brought back; any log entry can be undone where
 * that is possible. Nothing about learning is announced anywhere else: this screen is the place.
 */

import { useEffect, useMemo, useState } from "react";
import { askGary } from "../components/Guard";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import { ApiError, type Learning as LearningData, type Lesson, type LogEntry } from "../lib/api";
import { openSettings, useGary, type Route } from "../lib/context";
import { useLoad } from "../lib/hooks";
import {
  SOURCE_LABEL,
  capLine,
  clockTime,
  dreamLine,
  entryChange,
  entryTitle,
  lessonMeta,
  undoState,
} from "../lib/learning";
import { ago } from "../lib/strings";
import { part } from "../lib/parts";

export function Learning({ go }: { go: (r: Route) => void }) {
  const { client } = useGary();
  const [agent, setAgent] = useState<string | null>(null);
  const [older, setOlder] = useState<LogEntry[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const loaded = useLoad(() => client.learning(agent), [client, agent], 8_000);
  const data = loaded.data;

  useEffect(() => setOlder([]), [agent]);

  const act = async (key: string, work: () => Promise<LearningData>) => {
    setBusy(key);
    setProblem(null);
    try {
      await work();
      setOlder([]);
      await loaded.reload();
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : String(error));
    } finally {
      setBusy(null);
    }
  };

  const openSession = (id: string) => go({ name: "chat", id });
  const lessons = data?.lessons ?? [];
  const live = lessons.filter((lesson) => lesson.status !== "retired");
  const retired = lessons.filter((lesson) => lesson.status === "retired");
  const log = [...(data?.log ?? []), ...older];
  const changesByDream = useMemo(() => {
    const counts = new Map<number, number>();
    for (const entry of data?.log ?? []) {
      if (entry.dream_id) counts.set(entry.dream_id, (counts.get(entry.dream_id) ?? 0) + 1);
    }
    return counts;
  }, [data?.log]);

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Learning</b>
            {data && (
              <label className="lagent">
                <span className="mut">Agent</span>
                <select
                  className="finput"
                  aria-label="Agent"
                  value={data.agent}
                  onChange={(e) => setAgent(e.target.value)}
                  data-testid="learning-agent"
                >
                  {data.agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </>
        }
      >
        {data && (
          <button
            {...part("button")} className="ab"
            disabled={data.dreaming || busy === "dream"}
            onClick={() => void act("dream", () => client.dreamNow(data.agent))}
            data-testid="dream-now"
            title="Look over the sessions since the last dream now"
          >
            {data.dreaming || busy === "dream" ? <Spinner /> : <Icon name="sparkle" small />}
            {data.dreaming ? "Dreaming" : "Dream now"}
          </button>
        )}
      </TopBar>
      <div className="hgrid lgrid">
        <section className="center">
          <div className="sh" {...part("section-heading")}>
            <h2>Log</h2>
            <span className="mut">Every change live learning and dreaming made, newest first</span>
          </div>
          {problem && (
            <div className="banner err" data-testid="learning-problem">
              {problem}
            </div>
          )}
          {loaded.error && !data && <div {...part("card")} className="none glass">{loaded.error.message}</div>}
          {!data && !loaded.error && (
            <div className="mnote">
              <Spinner /> Reading what Gary learned...
            </div>
          )}
          {data && log.length === 0 && (
            <div {...part("card")} className="none glass lnone">
              <b>Nothing learned yet.</b> When you correct Gary, it saves the rule here, and every
              night dreaming looks over the day's sessions. You can change or undo all of it.
            </div>
          )}
          <div className="llog" data-testid="learning-log">
            {log.map((entry) => (
              <EntryRow
                key={entry.id}
                entry={entry}
                busy={busy === `undo${entry.id}`}
                onUndo={() =>
                  void act(`undo${entry.id}`, async () => {
                    const yes = await askGary({
                      title: "Undo this change?",
                      lines: [`${entry.action} ${entry.target}`, "An undo cannot itself be undone."],
                      yes: "Undo it",
                      danger: true,
                    });
                    return yes ? client.undoEntry(entry.id) : (data as LearningData);
                  })
                }
                onSession={openSession}
              />
            ))}
          </div>
          {data && data.log.length >= 50 && (
            <button
              {...part("button")} className="ab lmore"
              onClick={async () => {
                const last = log[log.length - 1];
                const page = await client.learningLog(data.agent, last.id);
                setOlder((prev) => [...prev, ...page.log]);
              }}
            >
              Show older
            </button>
          )}
        </section>

        <section className="rcol">
          {data && (
            <div {...part("card")} className="card glass" data-testid="learning-rules">
              <div className="ch">
                <b>Rules in the prompt</b>
                <span className="mut mono">{live.filter((l) => l.in_prompt).length}</span>
              </div>
              <p className="fine">
                New sessions start with these ({capLine(lessons, data.cap)}). A rule you edit,
                retire or bring back is yours: dreaming leaves it alone.
              </p>
              {live.length === 0 && <p className="fine lempty">No rules yet.</p>}
              {live.map((lesson) => (
                <LessonRow
                  key={lesson.id}
                  lesson={lesson}
                  busy={busy === `l${lesson.id}`}
                  onSave={(text) => void act(`l${lesson.id}`, () => client.changeLesson(lesson.id, { text }))}
                  onRetire={() =>
                    void act(`l${lesson.id}`, () => client.changeLesson(lesson.id, { status: "retired" }))
                  }
                  onSession={openSession}
                />
              ))}
            </div>
          )}
          {data && retired.length > 0 && (
            <details {...part("card")} className="card glass lretired" data-testid="learning-retired">
              <summary>
                <b>Retired</b> <span className="mut mono">{retired.length}</span>
              </summary>
              {retired.map((lesson) => (
                <LessonRow
                  key={lesson.id}
                  lesson={lesson}
                  busy={busy === `l${lesson.id}`}
                  onRestore={() =>
                    void act(`l${lesson.id}`, () => client.changeLesson(lesson.id, { status: "active" }))
                  }
                  onSession={openSession}
                />
              ))}
            </details>
          )}
          {data && (
            <div {...part("card")} className="card glass" data-testid="learning-dreams">
              <div className="ch">
                <b>Dreaming</b>
                <span className="mut mono">
                  {data.settings.dream && data.next_dream
                    ? `next ${clockTime(data.next_dream)}`
                    : "off"}
                </span>
              </div>
              <p className="fine">
                {data.settings.dream
                  ? `Every night at ${data.settings.dream_at} Gary looks over the sessions since the last dream and tidies lessons, skills${data.memory ? " and memory" : ""}.`
                  : "Nightly dreaming is off."}{" "}
                <button className="linkish" onClick={() => openSettings(go, "learning")}>
                  Settings
                </button>
              </p>
              {data.dreams.length === 0 && <p className="fine lempty">No dreams yet.</p>}
              {data.dreams.map((dream) => (
                <div className="ldream" key={dream.id}>
                  <div className="ldh">
                    <i className={`chip ${dream.status === "failed" ? "err" : dream.status === "running" ? "run" : dream.status === "skipped" ? "idle" : "ok"}`}>
                      {dream.status}
                    </i>
                    <span className="mono mut">{ago(dream.started_at)}</span>
                    <span className="ldl">{dreamLine(dream, changesByDream.get(dream.id) ?? 0)}</span>
                  </div>
                  {dream.summary && <Summary text={dream.summary} />}
                  {dream.session_id && dream.status !== "skipped" && (
                    <button className="linkish sm" onClick={() => openSession(dream.session_id!)}>
                      Read the dream
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}

/** A dream's own words, five lines until clicked. */
function Summary({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <p className={`fine lsum${open ? " open" : ""}`} onClick={() => setOpen(!open)} title={open ? "" : "Show all"}>
      {text}
    </p>
  );
}

function EntryRow({
  entry,
  busy,
  onUndo,
  onSession,
}: {
  entry: LogEntry;
  busy: boolean;
  onUndo: () => void;
  onSession: (id: string) => void;
}) {
  const change = entryChange(entry);
  const undo = undoState(entry);
  const [sure, setSure] = useState(false);
  return (
    <div className={`lentry glass${entry.undone_at ? " undone" : ""}`} data-testid="log-entry">
      <div className="leh">
        <i className={`chip src-${entry.source}`}>{SOURCE_LABEL[entry.source]}</i>
        <b>{entryTitle(entry)}</b>
        <span className="mono mut" title={new Date(entry.at * 1000).toLocaleString()}>
          {ago(entry.at)}
        </span>
        <span className="grow" />
        {undo.can && !sure && (
          <button {...part("button")} className="ab sm" onClick={() => (undo.note ? setSure(true) : onUndo())} disabled={busy}>
            {busy ? <Spinner /> : <Icon name="refresh" small />}
            Undo
          </button>
        )}
        {!undo.can && undo.label && <i className="chip idle">{undo.label}</i>}
      </div>
      {(change.before.length > 0 || change.after.length > 0) && (
        <div className="ldiff">
          {change.before.map((line, i) => (
            <div className="was" key={`b${i}`}>
              {line}
            </div>
          ))}
          {change.after.map((line, i) => (
            <div className="now" key={`a${i}`}>
              {line}
            </div>
          ))}
        </div>
      )}
      {entry.note && entry.action !== "undo" && <p className="fine lwhy">{entry.note}</p>}
      <div className="lfoot">
        {entry.session_id && entry.action !== "undo" && (
          <button className="linkish sm" onClick={() => onSession(entry.session_id!)}>
            {entry.session_kind === "dream" ? "The dream" : "Evidence"}: {entry.session_title || entry.session_id}
          </button>
        )}
        {undo.note && !entry.undone_at && <span className="fine">{undo.note}</span>}
      </div>
      {sure && (
        <div className="btns lsure">
          <span className="fine">Undo anyway? {undo.note}</span>
          <button {...part("button")} className="ab sm" onClick={() => setSure(false)}>
            Keep
          </button>
          <button
            {...part("button", "button-primary")} className="gen sm"
            onClick={() => {
              setSure(false);
              onUndo();
            }}
          >
            Undo
          </button>
        </div>
      )}
    </div>
  );
}

function LessonRow({
  lesson,
  busy,
  onSave,
  onRetire,
  onRestore,
  onSession,
}: {
  lesson: Lesson;
  busy: boolean;
  onSave?: (text: string) => void;
  onRetire?: () => void;
  onRestore?: () => void;
  onSession: (id: string) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(lesson.text);
  useEffect(() => setText(lesson.text), [lesson.text]);
  return (
    <div className={`lrule${lesson.in_prompt ? "" : " out"}`} data-testid="lesson">
      {editing ? (
        <textarea
          className="finput prompt ledit"
          value={text}
          maxLength={300}
          rows={3}
          aria-label={`Lesson ${lesson.id}`}
          onChange={(e) => setText(e.target.value)}
          autoFocus
        />
      ) : (
        <p className="ltext">{lesson.text}</p>
      )}
      <div className="lmeta">
        <span className="mono mut">#{lesson.id}</span>
        <i className={`chip src-${lesson.locked || lesson.status === "edited" ? "you" : lesson.source}`}>
          {lesson.locked || lesson.status === "edited" ? "yours" : SOURCE_LABEL[lesson.source]}
        </i>
        <span className="mut">{lessonMeta(lesson)}</span>
        {lesson.status !== "retired" && !lesson.in_prompt && <span className="mut">over the cap</span>}
      </div>
      {lesson.session_id && (
        <button className="linkish sm" onClick={() => onSession(lesson.session_id!)}>
          Learned in: {lesson.session_title || lesson.session_id}
        </button>
      )}
      <div className="lacts">
        {editing ? (
          <>
            <button {...part("button")} className="ab sm" onClick={() => (setEditing(false), setText(lesson.text))}>
              Cancel
            </button>
            <button
              {...part("button", "button-primary")} className="gen sm"
              disabled={busy || !text.trim() || text.trim() === lesson.text}
              onClick={() => {
                onSave?.(text.trim());
                setEditing(false);
              }}
            >
              Save
            </button>
          </>
        ) : (
          <>
            {onSave && (
              <button {...part("button")} className="ab sm" onClick={() => setEditing(true)} disabled={busy}>
                <Icon name="pen" small />
                Edit
              </button>
            )}
            {onRetire && (
              <button {...part("button")} className="ab sm" onClick={onRetire} disabled={busy}>
                <Icon name="minus" small />
                Retire
              </button>
            )}
            {onRestore && (
              <button {...part("button")} className="ab sm" onClick={onRestore} disabled={busy}>
                <Icon name="refresh" small />
                Bring back
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
}
