/** The web UI's sign-in: the token once, traded for a session cookie. */

import { useEffect, useRef, useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { Quiff } from "../components/Quiff";
import type { QuiffState } from "../lib/quiff";

const BRAND: QuiffState[] = ["idle"];
import { Backdrop } from "../components/Shell";
import { WebAuthError, signIn, type WebSession } from "../lib/web";
import { part } from "../lib/parts";

export function Login({
  reason,
  onSignedIn,
}: {
  reason?: string | null;
  onSignedIn: (session: WebSession) => void;
}) {
  const [token, setToken] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wait, setWait] = useState(0);
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => box.current?.focus(), []);

  // Count down a rate limit, so the button says when it can be pressed again.
  useEffect(() => {
    if (wait <= 0) return;
    const timer = window.setTimeout(() => setWait((n) => n - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [wait]);

  const submit = async () => {
    if (busy || wait > 0) return;
    setBusy(true);
    setError(null);
    try {
      const session = await signIn(token);
      setToken("");
      onSignedIn(session);
    } catch (caught) {
      const failure = caught as WebAuthError;
      setError(failure.message);
      if (failure.kind === "limited") setWait(failure.retry ?? 60);
      setBusy(false);
      box.current?.select();
    }
  };

  return (
    <div className="connect web-login">
      <Backdrop />
      <form
        {...part("card")} className="card glass"
        data-testid="login"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div className="brand">
          <div className="wsl quiffy">
            <Quiff state="idle" size="full" scale={2} states={BRAND} title="Gary" />
          </div>
          <div>
            <b>Gary</b>
            <span>{window.location.host}</span>
          </div>
        </div>
        <h1>Sign in to Gary</h1>
        <p className="lead">
          The desktop app in your browser: chat with Gary, and see his sessions, jobs, skills
          and memory.
        </p>
        {reason && !error && <div className="banner">{reason}</div>}
        <div className="field">
          <label htmlFor="token">Token</label>
          <div className="inp">
            <input
              id="token"
              ref={box}
              type={show ? "text" : "password"}
              autoComplete="current-password"
              spellCheck={false}
              value={token}
              placeholder="The token from serve.token"
              onChange={(e) => setToken(e.target.value)}
            />
            <button
              type="button"
              title={show ? "Hide" : "Show"}
              aria-label={show ? "Hide the token" : "Show the token"}
              onClick={() => setShow((v) => !v)}
            >
              <Icon name="eye" small />
            </button>
          </div>
          <span className="hint">
            It is in <code>~/.gary/serve.token</code> on the machine that runs Gary. The browser
            keeps a session cookie, never the token.
          </span>
        </div>
        {error && (
          <div className="banner err" data-testid="login-error" role="alert">
            <Icon name="x" small />
            <span className="grow">{error}</span>
          </div>
        )}
        <div className="btns">
          <span className="grow" />
          <button {...part("button", "button-primary")} className="gen" type="submit" disabled={busy || wait > 0 || !token.trim()}>
            {busy ? <Spinner /> : <Icon name="arrow" small />}
            {wait > 0 ? `Wait ${wait} s` : "Sign in"}
          </button>
        </div>
      </form>
    </div>
  );
}
