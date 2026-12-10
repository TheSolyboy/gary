/**
 * Which job kinds run a script. The daemon runs the script of a "script", a "gate" and a "watch"
 * job the same way (outside the sandbox when the job is trusted: `gary/jobs/runner.py`, `check`
 * asks for a script on every kind but "agent"). So the app asks on the same rule, and a kind it
 * does not know yet counts as one that runs a script: a new kind asks once too often rather than
 * once too little.
 */
export function runsScript(kind: string | undefined | null): boolean {
  return (kind ?? "agent") !== "agent";
}

/** A job that, when it runs, runs a script outside the sandbox. */
export function runsUnboxed(job: { kind?: string | null; trusted?: boolean | null }): boolean {
  return runsScript(job.kind) && Boolean(job.trusted);
}
