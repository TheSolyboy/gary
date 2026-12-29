/**
 * Jobs: what Gary runs on a schedule (a prompt, a script, a script that gates a prompt, or a
 * script it watches), their runs and what each delivered, run now, and add, edit or delete. A
 * delivery lands in the job's chat in the Inbox (the sessions' Jobs group) with a push to the
 * phone when that is set up.
 */

import { useEffect, useState } from "react";
import { askGary, type Ask } from "../components/Guard";
import { Icon, Spinner } from "../components/Icons";
import { JobChats } from "../components/JobChats";
import { Markdown } from "../components/Markdown";
import { ModelPicker } from "../components/Pickers";
import { TopBar } from "../components/Shell";
import {
  JOB_SESSIONS_API,
  ORCHESTRATORS_API,
  ORCHESTRATOR_API,
  type Delivery,
  type Job,
  type JobFields,
  type JobKind,
  type JobRun,
  type JobsAnswer,
} from "../lib/api";
import { agentOf, useAgents } from "../lib/agents";
import { useGary, type Route } from "../lib/context";
import { describeCron, looksLikeCron } from "../lib/cron";
import { useCached, useTicker } from "../lib/hooks";
import { cacheKey, invalidate } from "../lib/cache";
import { useOrchestrators } from "../lib/orchestrators";
import { ago, deliveryShort, deliveryText, duration, homePath, modelLabel, until } from "../lib/strings";
import { part } from "../lib/parts";
import { runsScript, runsUnboxed } from "../lib/jobkind";

const chatCount = (count: number) => (count === 1 ? "its chat" : `its ${count} chats`);

/** What goes with a job, and where its chats are when they stay. An older Gary (below API 46) does
 * not say whether it has any. */
function deleteSays(chats: number | undefined): string {
  if (chats === undefined) return "The job and its schedule go. Chats it delivered stay in the Inbox.";
  if (chats === 0) return "The job and its schedule go. It has no chats.";
  return `The job and its schedule go. If you keep ${chatCount(chats)}, look in the Inbox, or here under Chats without a job.`;
}

type Panel = { kind: "view" } | { kind: "new" } | { kind: "edit"; job: Job };

export function Jobs({ go }: { go: (r: Route) => void }) {
  const { client, refreshStatus, health } = useGary();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [panel, setPanel] = useState<Panel>({ kind: "view" });
  const [openRun, setOpenRun] = useState<number | null>(null);
  const [kick, setKick] = useState(0);
  // opens with the jobs it showed last time (the same entry as Home's) and refreshes behind it
  const jobs = useCached(cacheKey(client, "jobs"), () => client.jobs(), [client, kick], 5_000, { persist: true });
  const list = jobs.data?.jobs ?? [];
  const selected = list.find((job) => job.id === selectedId) ?? null;
  const running = list.some((job) => job.last_run?.status === "running" || job.running);
  const agents = useAgents(client, health.api ?? 1);
  useTicker(true, 15_000);

  useEffect(() => {
    if (!selectedId && list.length) setSelectedId(list[0].id);
  }, [list, selectedId]);

  const runs = useCached(
    selectedId ? cacheKey(client, `jobs:runs:${selectedId}`) : null,
    () => (selectedId ? client.jobRuns(selectedId) : Promise.resolve({ runs: [] as JobRun[] })),
    [client, selectedId, kick, selected?.last_run?.status, selected?.last_run?.id],
    running ? 3_000 : 30_000,
    { group: "job-runs", max: 12 },
  );

  const changed = async (id?: string) => {
    // a job added, changed, run or deleted: what any screen kept of the jobs is old now
    invalidate(cacheKey(client, "jobs"), { refetch: false });
    setKick((k) => k + 1);
    if (id !== undefined) setSelectedId(id);
    await refreshStatus();
  };

  return (
    <>
      <TopBar crumbs={<b>Jobs</b>}>
        <button {...part("button")} className="ab" onClick={() => setPanel({ kind: "new" })} data-testid="new-job">
          <Icon name="plus" small />
          New job
        </button>
      </TopBar>
      <div className="hgrid jgrid">
        <section className="center">
          <div {...part("section-heading")} className="sh">
            <h2>Scheduled</h2>
            <span className="mut">
              {list.length ? `${list.length} ${list.length === 1 ? "job" : "jobs"}` : ""}
            </span>
          </div>
          <div {...part("card", "table")} className="tbl glass jtbl" data-testid="jobs-table">
            <div className="tr th">
              <span>Job</span>
              <span>Schedule</span>
              <span>Next</span>
              <span>Last run</span>
            </div>
            {jobs.error && !jobs.data && <div className="none">{jobs.error.message}</div>}
            {jobs.data && list.length === 0 && (
              <div className="none jempty">
                <b>No jobs yet.</b> A job is a prompt Gary runs on a schedule, such as a morning
                report or a nightly check of the server.{" "}
                <button className="linkish" onClick={() => setPanel({ kind: "new" })}>
                  Add one
                </button>
              </div>
            )}
            {list.map((job) => (
              <button
                key={job.id}
                className={`tr${job.id === selectedId ? " sel" : ""}`}
                onClick={() => {
                  setSelectedId(job.id);
                  setOpenRun(null);
                  if (panel.kind === "edit") setPanel({ kind: "view" });
                }}
              >
                <span className="nm">
                  <b>{job.name}</b>
                  <em>
                    <i className="jkind" data-testid="job-kind">
                      {job.kind ?? "agent"}
                    </i>
                    <i className="jto" title={`Results go to ${deliveryText(job.deliver, job.deliver_to)}`} data-testid="job-to">
                      to {deliveryShort(job.deliver, job.deliver_to)}
                    </i>
                    {job.agent && job.agent !== "gary" ? `${agentOf(agents, job.agent).name} · ` : ""}
                    {((job.kind === "script" ? job.script : job.prompt || job.script) ?? "").replace(/\s+/g, " ")}
                  </em>
                </span>
                <span className="nm">
                  <b className="sched">{scheduleText(job)}</b>
                  <em className="mono">{job.schedule === "once" ? "one time" : job.schedule}</em>
                </span>
                <span className="mono">
                  {!job.enabled ? (
                    <i className="chip idle">paused</i>
                  ) : job.next_run_at ? (
                    until(job.next_run_at)
                  ) : (
                    "–"
                  )}
                </span>
                <span>
                  <RunChip run={job.last_run} />
                </span>
              </button>
            ))}
          </div>

          {selected && (
            <>
              <div {...part("section-heading")} className="sh" style={{ marginTop: 20 }}>
                <h2>Runs</h2>
                <span className="mut">{selected.name}</span>
              </div>
              <div className="runs" data-testid="job-runs">
                {runs.data && runs.data.runs.length === 0 && (
                  <div {...part("card")} className="none glass rnone">Not run yet. Run now to try it.</div>
                )}
                {runs.data?.runs.map((run) => (
                  <RunRow
                    key={run.id}
                    run={run}
                    main={selected?.deliver === "main" || selected?.deliver === "session"}
                    open={openRun === run.id}
                    onToggle={() => setOpenRun(openRun === run.id ? null : run.id)}
                    onSession={(id) => go({ name: "chat", id })}
                  />
                ))}
              </div>
            </>
          )}
          <JobChats kick={kick} onOpen={(id) => go({ name: "chat", id })} />
        </section>

        <section className="rcol">
          {panel.kind === "new" && (
            <JobEditor
              answer={jobs.data ?? undefined}
              agents={agents.map((a) => ({ id: a.id, name: a.name }))}
              onCancel={() => setPanel({ kind: "view" })}
              onSaved={(job) => {
                setPanel({ kind: "view" });
                void changed(job.id);
              }}
            />
          )}
          {panel.kind === "edit" && (
            <JobEditor
              job={panel.job}
              answer={jobs.data ?? undefined}
              agents={agents.map((a) => ({ id: a.id, name: a.name }))}
              onCancel={() => setPanel({ kind: "view" })}
              onSaved={(job) => {
                setPanel({ kind: "view" });
                void changed(job.id);
              }}
            />
          )}
          {panel.kind === "view" && selected && (
            <JobCard
              job={selected}
              answer={jobs.data ?? undefined}
              agentName={agentOf(agents, selected.agent ?? "gary").name}
              onOpenChat={(id) => go({ name: "chat", id })}
              onEdit={() => setPanel({ kind: "edit", job: selected })}
              onChanged={() => void changed()}
              onDeleted={() => {
                setSelectedId(null);
                void changed();
              }}
              onRan={() => {
                setOpenRun(null);
                void changed();
              }}
            />
          )}
          {panel.kind === "view" && !selected && jobs.data && (
            <div {...part("card")} className="card glass">
              <div className="ch">
                <b>Jobs</b>
              </div>
              <p className="fine">
                A job runs a prompt, a script, or a script that decides whether the prompt runs.
                What it delivers lands in its chat in the Inbox (the Jobs group beside Chat), where
                you can answer. Jobs run while gary serve runs.
              </p>
              <div className="acts" style={{ marginTop: 12 }}>
                <button {...part("button", "button-primary")} className="gen sm" onClick={() => setPanel({ kind: "new" })}>
                  <Icon name="plus" small />
                  New job
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </>
  );
}

function RunChip({ run }: { run: JobRun | null }) {
  if (!run) return <i className="chip idle">never</i>;
  if (run.status === "running") {
    return (
      <i className="chip run">
        <Spinner />
        running
      </i>
    );
  }
  return (
    <span className="rchip">
      <i className={`chip ${run.status === "ok" ? (run.delivered || run.delivered === undefined ? "ok" : "idle") : "err"}`}>
        {run.status !== "ok" ? "failed" : run.delivered === false ? run.note || "kept" : "delivered"}
      </i>
      <em className="mut">{ago(run.started_at)}</em>
    </span>
  );
}

/** The schedule in words: a cron line described, or a one-time run's date. */
function scheduleText(job: Job): string {
  if (job.schedule === "once") {
    return job.once_at
      ? `Once, ${new Date(job.once_at * 1000).toLocaleString("en-GB", {
          day: "numeric",
          month: "short",
          year: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        })}`
      : "Once";
  }
  const words = describeCron(job.schedule);
  return job.timezone ? `${words} (${job.timezone})` : words;
}

const KIND_TEXT: Record<JobKind, string> = {
  agent: "Agent: answers the prompt",
  script: "Script: delivers its output",
  gate: "Gate: script first, the agent only when it has something",
  watch: "Watch: the agent runs when the script's output changes",
};

function RunRow({
  run,
  main,
  open,
  onToggle,
  onSession,
}: {
  run: JobRun;
  /** The job delivers to an orchestrator or a session: what it said is not in the Inbox. */
  main: boolean;
  open: boolean;
  onToggle: () => void;
  onSession: (id: string) => void;
}) {
  const { client } = useGary();
  const live = run.status === "running";
  useTicker(live);
  const took = (run.finished_at ?? Date.now() / 1000) - run.started_at;
  // the run's session may have been deleted since: then the run shows without a link
  const [gone, setGone] = useState(false);
  useEffect(() => {
    if (!open || !run.session_id) return;
    let alive = true;
    client.session(run.session_id).then(
      () => alive && setGone(false),
      (error: { status?: number }) => alive && setGone(error.status === 404),
    );
    return () => {
      alive = false;
    };
  }, [client, open, run.session_id]);
  const first = (run.error || run.output || "").replace(/\s+/g, " ").trim();
  return (
    <div className={`run glass${open ? " open" : ""}`} data-testid="job-run">
      <button className="rhead" onClick={onToggle} aria-expanded={open}>
        <span className={`tic ${live ? "run" : run.status === "ok" ? "ok" : "err"}`}>
          {live ? <Spinner /> : <Icon name={run.status === "ok" ? "check" : "x"} small />}
        </span>
        <span className="rwhen mono">
          {new Date(run.started_at * 1000).toLocaleString("en-GB", {
            weekday: "short",
            day: "numeric",
            month: "short",
            hour: "2-digit",
            minute: "2-digit",
          })}
        </span>
        <span className="rfirst">
          {live ? "running…" : first || (run.note ? <span className="jrnote">{run.note}: nothing delivered</span> : "no output")}
        </span>
        <em className="mono">{duration(took)}</em>
        <Icon name={open ? "down" : "chevron"} small className="mut" />
      </button>
      {open && (
        <div className="rbody" data-testid="run-output">
          {run.error && (
            <div className="row-note err">
              <Icon name="x" small />
              {run.error}
            </div>
          )}
          {run.delivered && run.note && (
            <p className="fine" data-testid="run-note">
              It was {run.note}.
            </p>
          )}
          {run.output ? (
            <Markdown source={run.output} />
          ) : (
            !run.error && <p className="fine">No output.</p>
          )}
          {run.session_id && gone && (
            <p className="fine" data-testid="run-session-gone">
              Its session was deleted.
            </p>
          )}
          {run.session_id && !gone && (
            <div className="acts">
              <button {...part("button")} className="ab" onClick={() => onSession(run.session_id!)} data-testid="run-open-chat">
                <Icon name="chat" small />
                {run.delivered && !main ? "Open in the Inbox" : "Open the session"}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function JobCard({
  job,
  answer,
  agentName,
  onOpenChat,
  onEdit,
  onChanged,
  onDeleted,
  onRan,
}: {
  job: Job;
  answer?: JobsAnswer;
  agentName: string;
  onOpenChat: (id: string) => void;
  onEdit: () => void;
  onChanged: () => void;
  onDeleted: () => void;
  onRan: () => void;
}) {
  const { client, status } = useGary();
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    setConfirm(false);
    setProblem(null);
  }, [job.id]);

  // ask: what Gary asks in his own card first, while a theme's stylesheet is worn (Guard.tsx)
  const act = async (name: string, action: () => Promise<unknown>, then: () => void, ask?: Ask) => {
    setBusy(name);
    setProblem(null);
    try {
      if (ask && !(await askGary(ask))) return;
      await action();
      then();
    } catch (caught) {
      setProblem((caught as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const running = job.last_run?.status === "running" || Boolean(job.running);
  const kind = job.kind ?? "agent";
  /** A script (of a script, gate or watch job) that runs outside the sandbox when this job runs. */
  const unboxed = runsUnboxed(job);
  const push = answer?.push;
  const pushText =
    job.push === false || job.deliver === "silent"
      ? "off for this job"
      : !push
        ? "on"
        : push.ready
          ? `on (${push.devices} ${push.devices === 1 ? "phone" : "phones"})`
          : push.reason.startsWith("not set up")
            ? "not set up"
            : `on, but ${push.reason}`;

  return (
    <div {...part("card")} className="card glass" data-testid="job-card">
      <div className="ch jch">
        <b>{job.name}</b>
        <em className={job.enabled ? "o" : ""}>{job.enabled ? "on" : "paused"}</em>
        <button
          {...part("button", "button-icon")} className="tb sm"
          aria-label="Delete job"
          title="Delete job"
          onClick={() => setConfirm(true)}
          data-testid="delete-job"
        >
          <Icon name="trash" small />
        </button>
      </div>
      {job.prompt && <div className="jprompt">{job.prompt}</div>}
      <div className="kv" data-testid="job-kind-row">
        <span>Kind</span>
        <b title={KIND_TEXT[kind]}>{KIND_TEXT[kind].split(":")[0]}</b>
      </div>
      {kind !== "agent" && (
        <div className="kv">
          <span>Script</span>
          <b className="mono" title={job.trusted ? "runs outside the sandbox" : "runs in the sandbox"}>
            {job.script} <i className="mut">{job.trusted ? "trusted" : answer?.sandbox === false ? "no sandbox here" : "sandboxed"}</i>
          </b>
        </div>
      )}
      <div className="kv">
        <span>Schedule</span>
        <b>{scheduleText(job)}</b>
      </div>
      {job.schedule !== "once" && (
        <div className="kv">
          <span>Cron</span>
          <b className="mono">{job.schedule}</b>
        </div>
      )}
      <div className="kv">
        <span>Agent</span>
        <b>{agentName}</b>
      </div>
      <div className="kv jwhole">
        <span>Delivers to</span>
        <b>
          {deliveryText(job.deliver, job.deliver_to)}
          {job.continue ? ", one chat" : ""}
        </b>
      </div>
      {job.only_if && (
        <div className="kv jwhole">
          <span>Tells only if</span>
          <b data-testid="job-only-if">{job.only_if}</b>
        </div>
      )}
      <div className="kv" data-testid="job-push">
        <span>Push to iPhone</span>
        <b className={`jpush${pushText === "on" || pushText.startsWith("on (") ? "" : " off"}`} title={push?.reason || undefined}>
          {pushText}
        </b>
      </div>
      <div className="kv">
        <span>Next run</span>
        <b className="mono">
          {job.enabled && job.next_run_at
            ? new Date(job.next_run_at * 1000).toLocaleString("en-GB", {
                weekday: "short",
                hour: "2-digit",
                minute: "2-digit",
              })
            : "–"}
        </b>
      </div>
      <div className="kv">
        <span>Model</span>
        <b>
          {job.model
            ? modelLabel(job.model)
            : `default (${status ? modelLabel(status.model) : "…"})`}
        </b>
      </div>
      <div className="kv">
        <span>Directory</span>
        {job.cwd ? (
          <b className="mono" title={job.cwd}>
            {homePath(job.cwd)}
          </b>
        ) : (
          <b className="mut">where gary serve runs</b>
        )}
      </div>
      {job.source && (
        <div className="kv">
          <span>Imported</span>
          <b className="mono mut">{job.source.replace(/^hermes:/, "from Hermes ")}</b>
        </div>
      )}
      {job.last_run?.delivered && job.last_run.session_id && (
        <div className="acts" style={{ marginTop: 8 }}>
          <button {...part("button")} className="ab" onClick={() => onOpenChat(job.last_run!.session_id!)} data-testid="job-open-chat">
            <Icon name="chat" small />
            Open its chat
          </button>
        </div>
      )}
      {problem && (
        <div className="row-note err" style={{ marginTop: 8 }}>
          <Icon name="x" small />
          {problem}
        </div>
      )}
      {confirm ? (
        <div className="confirm" data-testid="job-confirm">
          <b>Delete {job.name}?</b>
          <span data-testid="job-delete-says">{deleteSays(job.chats)}</span>
          <div className="acts">
            {Boolean(job.chats) && (
              <button
                {...part("button", "button-danger")} className="ab danger solid"
                disabled={busy !== null}
                data-testid="job-delete-chats"
                onClick={() =>
                  void act("delete-chats", () => client.deleteJob(job.id, true), onDeleted, {
                    title: `Delete the job ${job.name} and ${chatCount(job.chats!)}?`,
                    lines: [`The job, its schedule and ${chatCount(job.chats!)} go for good, those in the Inbox too.`],
                    yes: "Delete",
                    danger: true,
                  })
                }
              >
                {busy === "delete-chats" ? <Spinner /> : <Icon name="trash" small />}
                Delete with {chatCount(job.chats!)}
              </button>
            )}
            <button
              {...part("button", "button-danger")} className="ab danger solid"
              disabled={busy !== null}
              data-testid="job-delete-confirm"
              onClick={() =>
                void act("delete", () => client.deleteJob(job.id), onDeleted, {
                  title: `Delete the job ${job.name}?`,
                  lines: [runsScript(kind) ? `script ${job.script ?? ""}` : "an agent job", deleteSays(job.chats)],
                  yes: "Delete",
                  danger: true,
                })
              }
            >
              {busy === "delete" ? <Spinner /> : <Icon name="trash" small />}
              {job.chats ? "Delete, keep the chats" : "Delete"}
            </button>
            <button {...part("button")} className="ab" onClick={() => setConfirm(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="acts jacts">
          <button
            {...part("button", "button-primary")} className="gen sm"
            disabled={busy !== null || running}
            data-testid="run-now"
            onClick={() =>
              void act(
                "run",
                () => client.runJob(job.id),
                onRan,
                unboxed
                  ? { title: `Run ${job.script} now, outside the sandbox?`, lines: [job.script ?? "", `${job.name} is trusted: its script runs with no sandbox.`], yes: "Hold to run", hold: true }
                  : undefined,
              )
            }
          >
            {busy === "run" || running ? <Spinner /> : <Icon name="play" small />}
            {running ? "Running" : "Run now"}
          </button>
          <button
            {...part("button")} className="ab"
            data-testid="job-resume"
            disabled={busy !== null}
            onClick={() =>
              void act(
                "pause",
                () => client.updateJob(job.id, { enabled: !job.enabled }),
                onChanged,
                unboxed && !job.enabled
                  ? {
                      title: `Resume ${job.name}? Its script runs outside the sandbox.`,
                      lines: [job.script ?? "", `Trusted: it runs with no sandbox, ${scheduleText(job)}.`],
                      yes: "Hold to resume",
                      hold: true,
                    }
                  : undefined,
              )
            }
          >
            <Icon name={job.enabled ? "pause" : "play"} small />
            {job.enabled ? "Pause" : "Resume"}
          </button>
          <button {...part("button")} className="ab" onClick={onEdit} data-testid="edit-job">
            <Icon name="pen" small />
            Edit
          </button>
        </div>
      )}
    </div>
  );
}

const PRESETS: [string, string][] = [
  ["Every morning", "0 7 * * *"],
  ["Weekdays", "0 7 * * 1-5"],
  ["Hourly", "0 * * * *"],
  ["Sundays", "0 8 * * 0"],
];

const DELIVERY_HINT: Record<Delivery, string> = {
  inbox: "Its own chat, in the Jobs group beside Chat.",
  main: "The orchestrator gets it as a note and decides whether to tell you.",
  session: "The agent there gets it and can act on it, after what it is doing now.",
  silent: "Only a run that fails goes to the Inbox.",
};

const KINDS: JobKind[] = ["agent", "script", "gate", "watch"];

/** A unix time as the value of a datetime-local input (local time), and back. */
function toLocalInput(stamp: number | null | undefined): string {
  if (!stamp) return "";
  const d = new Date(stamp * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function JobEditor({
  job,
  answer,
  agents,
  onCancel,
  onSaved,
}: {
  job?: Job;
  answer?: JobsAnswer;
  agents: { id: string; name: string }[];
  onCancel: () => void;
  onSaved: (job: Job) => void;
}) {
  const { client, status, health } = useGary();
  const several = (health.api ?? 1) >= ORCHESTRATORS_API;
  const hasMain = !several && (health.api ?? 1) >= ORCHESTRATOR_API;
  const toSessions = (health.api ?? 1) >= JOB_SESSIONS_API;
  const { list: inUse } = useOrchestrators(client, health.api ?? 1, 0);
  const targets = useCached(
    toSessions ? cacheKey(client, "job-targets") : null,
    () => (toSessions ? client.jobTargets() : Promise.resolve(null)),
    [client, toSessions],
  );
  // where it delivers now stays a choice when that was archived, resolved or deleted
  const kept = job?.deliver_to;
  const keep = <T extends { id: string }>(list: T[], one: T | null | undefined) =>
    one && !list.some((other) => other.id === one.id) ? [...list, one] : list;
  const orchestrators = keep<{ id: string; name: string }>(inUse, job?.deliver === "main" ? kept : null);
  const sessions = keep<{ id: string; name: string; gone?: boolean; orchestrator?: { name: string } | null }>(
    targets.data?.sessions ?? [],
    job?.deliver === "session" ? kept : null,
  );
  const [fields, setFields] = useState<JobFields>({
    name: job?.name ?? "",
    schedule: job && job.schedule !== "once" ? job.schedule : "0 7 * * *",
    prompt: job?.prompt ?? "",
    model: job?.model ?? null,
    cwd: job?.cwd ?? "",
    kind: job?.kind ?? "agent",
    script: job?.script ?? "",
    trusted: job?.trusted ?? false,
    agent: job?.agent ?? null,
    push: job?.push ?? true,
    deliver: job?.deliver ?? "inbox",
    ...((job?.deliver === "main" || job?.deliver === "session") && job.deliver_to ? { deliver_to: job.deliver_to.id } : {}),
    continue: job?.continue ?? false,
    once_at: job?.once_at ?? null,
    ...(toSessions ? { only_if: job?.only_if ?? "" } : {}),
  });
  const [once, setOnce] = useState(job?.schedule === "once");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const kind = fields.kind ?? "agent";
  const scripts = answer?.scripts ?? [];
  const valid =
    fields.name.trim() &&
    (kind === "script" || fields.prompt.trim()) &&
    (kind === "agent" || (fields.script ?? "").trim()) &&
    (once ? Boolean(fields.once_at) : looksLikeCron(fields.schedule));
  useEffect(() => setProblem(null), [fields]);

  const save = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const body: Partial<JobFields> = {
        ...fields,
        name: fields.name.trim(),
        schedule: once ? "" : fields.schedule.trim(),
        once_at: once ? fields.once_at : null,
        cwd: fields.cwd.trim(),
      };
      if (body.deliver !== "main" && body.deliver !== "session") delete body.deliver_to;
      // a script that will now run outside the sandbox (a new one, or another script): Gary asks
      // in his own card first while a theme's stylesheet is worn (Guard.tsx)
      const unboxed = runsUnboxed(fields);
      const was = job && runsUnboxed(job) ? job.script : null;
      if (unboxed && was !== body.script) {
        const yes = await askGary({
          title: `Run ${body.script} outside the sandbox?`,
          lines: [
            body.script ?? "",
            `${body.name} will be trusted: its script runs with no sandbox, so it can use sudo and Gary's protected files.`,
          ],
          yes: "Hold to trust it",
          hold: true,
        });
        if (!yes) {
          setBusy(false);
          return;
        }
      }
      const saved = job ? await client.updateJob(job.id, body) : await client.createJob(body as JobFields);
      onSaved(saved);
    } catch (caught) {
      setProblem((caught as Error).message);
      setBusy(false);
    }
  };

  return (
    <div {...part("card")} className="card glass jedit" data-testid="job-editor">
      <div className="ch">
        <b>{job ? `Edit ${job.name}` : "New job"}</b>
      </div>
      <div className="field">
        <label htmlFor="job-name">Name</label>
        <div className="inp sans">
          <input
            id="job-name"
            value={fields.name}
            placeholder="Morning report"
            onChange={(e) => setFields({ ...fields, name: e.target.value })}
          />
        </div>
      </div>
      <div className="field">
        <label>Kind</label>
        <div className="jkinds" role="radiogroup" aria-label="Kind" data-testid="job-kinds">
          {KINDS.map((k) => (
            <button
              key={k}
              role="radio"
              aria-checked={kind === k}
              className={kind === k ? "on" : ""}
              title={KIND_TEXT[k]}
              onClick={() => setFields({ ...fields, kind: k })}
            >
              {k}
            </button>
          ))}
        </div>
        <span className="hint">{KIND_TEXT[kind]}</span>
      </div>
      {kind !== "agent" && (
        <div className="field">
          <label htmlFor="job-script">Script</label>
          <div className="inp">
            <input
              id="job-script"
              list="job-scripts"
              value={fields.script ?? ""}
              spellCheck={false}
              placeholder="check.py" title="A file in the Gary home's scripts folder"
              onChange={(e) => setFields({ ...fields, script: e.target.value })}
            />
            <datalist id="job-scripts">
              {scripts.map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
          </div>
          <div className="jchecks">
            <label title="Outside the sandbox: for scripts that need sudo or Gary's protected files">
              <input
                type="checkbox"
                checked={Boolean(fields.trusted)}
                onChange={(e) => setFields({ ...fields, trusted: e.target.checked })}
              />
              Trusted (no sandbox)
            </label>
          </div>
        </div>
      )}
      <div className="field">
        <label htmlFor="job-schedule">When</label>
        <div className="presets">
          <button className={!once ? "on" : ""} onClick={() => setOnce(false)}>
            On a schedule
          </button>
          <button className={once ? "on" : ""} onClick={() => setOnce(true)} data-testid="job-once">
            One time
          </button>
        </div>
        {once ? (
          <div className="inp">
            <input
              id="job-schedule"
              type="datetime-local"
              value={toLocalInput(fields.once_at)}
              onChange={(e) =>
                setFields({ ...fields, once_at: e.target.value ? new Date(e.target.value).getTime() / 1000 : null })
              }
            />
          </div>
        ) : (
          <>
            <div className="inp">
              <input
                id="job-schedule"
                value={fields.schedule}
                spellCheck={false}
                onChange={(e) => setFields({ ...fields, schedule: e.target.value })}
              />
            </div>
            <span className="hint">
              {looksLikeCron(fields.schedule)
                ? describeCron(fields.schedule)
                : "Five fields: minute hour day month weekday"}
            </span>
            <div className="presets">
              {PRESETS.map(([label, cron]) => (
                <button
                  key={cron}
                  className={fields.schedule.trim() === cron ? "on" : ""}
                  onClick={() => setFields({ ...fields, schedule: cron })}
                >
                  {label}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      {kind !== "script" && (
        <div className="field">
          <label htmlFor="job-prompt">Prompt</label>
          <textarea
            id="job-prompt"
            className="ta"
            rows={5}
            value={fields.prompt}
            placeholder={kind === "agent" ? "What Gary should do each time" : "What to do with the script's output"}
            onChange={(e) => setFields({ ...fields, prompt: e.target.value })}
          />
        </div>
      )}
      <div className="field">
        <label>Agent</label>
        <div className="jkinds" data-testid="job-agents">
          {(agents.length ? agents : [{ id: "gary", name: "Gary" }]).map((a) => (
            <button
              key={a.id}
              className={(fields.agent ?? "gary") === a.id ? "on" : ""}
              onClick={() => setFields({ ...fields, agent: a.id === "gary" ? null : a.id })}
            >
              {a.name}
            </button>
          ))}
        </div>
      </div>
      {kind !== "script" && (
        <div className="field">
          <label>Model</label>
          <div className="mrowpick">
            <ModelPicker
              model={fields.model ?? status?.model ?? ""}
              onPick={(model) => setFields({ ...fields, model })}
              {...part("button")} className="ab"
              up
            />
            {fields.model ? (
              <button className="linkish" onClick={() => setFields({ ...fields, model: null })}>
                Use the default
              </button>
            ) : (
              <span className="hint">the agent's default</span>
            )}
          </div>
        </div>
      )}
      {toSessions && kind !== "script" && (
        <div className="field">
          <label htmlFor="job-only-if">Tell only if</label>
          <div className="inp sans">
            <input
              id="job-only-if"
              value={fields.only_if ?? ""}
              maxLength={500}
              placeholder="the pull request has new comments"
              onChange={(e) => setFields({ ...fields, only_if: e.target.value })}
            />
          </div>
          <span className="hint">Empty: every time. A run that fails is always told.</span>
        </div>
      )}
      <div className="field">
        <label htmlFor="job-to">Send the answer to</label>
        <select
          id="job-to"
          className="finput"
          value={fields.deliver_to ? `${fields.deliver}:${fields.deliver_to}` : (fields.deliver ?? "inbox")}
          onChange={(e) => {
            const [deliver, id] = e.target.value.split(/:(.*)/s);
            setFields({ ...fields, deliver: deliver as Delivery, deliver_to: id || undefined });
          }}
          data-testid="job-to-select"
        >
          <option value="inbox">The Inbox</option>
          {!several && (hasMain || fields.deliver === "main") && <option value="main">The orchestrator</option>}
          {several && orchestrators.length > 0 && (
            <optgroup label="Orchestrators">
              {orchestrators.map((one) => (
                <option key={one.id} value={`main:${one.id}`}>
                  {one.name}
                </option>
              ))}
            </optgroup>
          )}
          {sessions.length > 0 && (
            <optgroup label="Sessions">
              {sessions.map((one) => (
                <option key={one.id} value={`session:${one.id}`}>
                  {one.name}
                  {one.gone ? " (deleted)" : one.orchestrator ? ` (${one.orchestrator.name})` : ""}
                </option>
              ))}
            </optgroup>
          )}
          <option value="silent">Nowhere (kept on the job)</option>
        </select>
        <span className="hint">{DELIVERY_HINT[fields.deliver ?? "inbox"]}</span>
        <div className="jchecks">
          <label title={answer?.push?.reason || undefined}>
            <input
              type="checkbox"
              checked={Boolean(fields.push) && fields.deliver !== "silent"}
              disabled={fields.deliver === "silent"}
              onChange={(e) => setFields({ ...fields, push: e.target.checked })}
            />
            Push to iPhone{answer?.push && !answer.push.ready ? " (not set up)" : ""}
          </label>
          <label title="Every run goes into one chat that grows">
            <input
              type="checkbox"
              checked={Boolean(fields.continue)}
              onChange={(e) => setFields({ ...fields, continue: e.target.checked })}
            />
            One chat for every run
          </label>
        </div>
      </div>
      <div className="field">
        <label htmlFor="job-cwd">Directory</label>
        <div className="inp">
          <input
            id="job-cwd"
            value={fields.cwd}
            spellCheck={false}
            placeholder="/home/you/project (optional)"
            onChange={(e) => setFields({ ...fields, cwd: e.target.value })}
          />
        </div>
      </div>
      {problem && (
        <div className="row-note err" data-testid="job-error">
          <Icon name="x" small />
          {problem}
        </div>
      )}
      <div className="acts" style={{ marginTop: 10 }}>
        <button
          {...part("button", "button-primary")} className="gen sm"
          disabled={!valid || busy}
          onClick={() => void save()}
          data-testid="save-job"
        >
          {busy ? <Spinner /> : <Icon name="check" small />}
          {job ? "Save" : "Add job"}
        </button>
        <button {...part("button")} className="ab" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </div>
  );
}
