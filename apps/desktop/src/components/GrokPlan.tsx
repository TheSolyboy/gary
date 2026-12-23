/** Settings > Providers: sign in to the Grok subscription, switch it on and off, sign out. */

import { useCallback, useEffect, useRef, useState } from "react";
import { openOutside } from "../lib/artifacts";
import { useGary } from "../lib/context";
import { getGrok, signingIn, signInGrok, signOutGrok, stopGrok, xaiLink, type GrokState } from "../lib/grok";
import { part } from "../lib/parts";

const EVERY_MS = 2000;

export function GrokPlan({
  change,
  onModels,
}: {
  change: (changes: Record<string, unknown>) => Promise<void>;
  /** The models to pick from are others now. */
  onModels: () => void;
}) {
  const { client } = useGary();
  const [state, setState] = useState<GrokState | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const waiting = state !== null && signingIn(state);
  const models = useRef(onModels);
  models.current = onModels;

  const read = useCallback(() => getGrok(client).then(setState), [client]);

  useEffect(() => {
    read().catch((error: Error) => setProblem(error.message));
  }, [read]);

  // while the owner is at x.ai with the code
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => void read().catch(() => {}), EVERY_MS);
    return () => window.clearInterval(timer);
  }, [waiting, read]);

  const ready = Boolean(state?.signed_in && state.enabled);
  const before = useRef<boolean | null>(null);
  useEffect(() => {
    if (state === null) return;
    if (before.current !== null && before.current !== ready) models.current();
    before.current = ready;
  }, [state, ready]);

  const act = async (work: () => Promise<GrokState | void>) => {
    setProblem("");
    setBusy(true);
    try {
      const next = await work();
      if (next) setState(next);
      else await read();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  };

  if (state === null) return problem ? <p className="fine err">{problem}</p> : null;
  const link = xaiLink(state.login.url);
  const failed = problem || state.login.error;

  return (
    <div data-testid="grok-plan">
      <div className="seg-row seg-wide">
        <span>
          Use your Grok plan
          <br />
          <span className="fine">{hint(state)}</span>
        </span>
        <span className="btns">
          {state.signed_in && !waiting && (
            <button
              {...part("button")}
              className="ab sm"
              disabled={busy}
              onClick={() => void act(() => change({ grok_subscription: !state.enabled }))}
              data-testid="grok-switch"
            >
              {state.enabled ? "Turn off" : "Turn on"}
            </button>
          )}
          {state.signed_in && !waiting && (
            <button {...part("button")} className="ab sm" disabled={busy} onClick={() => void act(() => signOutGrok(client))}>
              Sign out
            </button>
          )}
          {state.installed && !waiting && (
            <button
              {...part("button")}
              className="ab sm"
              disabled={busy}
              onClick={() => void act(() => signInGrok(client))}
              data-testid="grok-sign-in"
            >
              {state.signed_in ? "Sign in again" : "Sign in"}
            </button>
          )}
        </span>
      </div>
      {!state.installed && (
        <p className="fine">
          Install it on that machine first: <code>{state.install}</code>
        </p>
      )}
      {waiting && (
        <div className="sub-warn" data-testid="grok-code">
          {link ? (
            <p>
              Open xAI's page, sign in with the account that has the plan, and check that it shows the code{" "}
              <b className="mono">{state.login.code}</b>
            </p>
          ) : (
            <p>Asking xAI for a code.</p>
          )}
          <div className="btns">
            {link && (
              <button {...part("button", "button-primary")} className="gen sm" onClick={() => void openOutside(link)}>
                Open xAI
              </button>
            )}
            <button {...part("button")} className="ab" onClick={() => void act(() => stopGrok(client))}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {failed && !waiting && (
        <p className="fine err" role="alert">
          {failed}
        </p>
      )}
    </div>
  );
}

function hint(state: GrokState): string {
  if (!state.installed) return "Runs Grok on SuperGrok or X Premium+. Needs xAI's grok command on the machine Gary runs on.";
  if (state.signed_in && state.enabled)
    return 'On. Models under "grok" use your plan, through xAI\'s own grok command. Gary stops when the plan is used up.';
  if (state.signed_in) return "Signed in, but off: its models cannot be picked.";
  if (state.enabled) return "On, but not signed in.";
  return "Run Grok on SuperGrok or X Premium+, through xAI's own grok command, instead of an API key.";
}
