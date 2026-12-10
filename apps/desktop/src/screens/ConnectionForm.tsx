/** The connection form, on first start and in Settings: address, token, test, remember. */

import { useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { ApiError, GaryClient, type Connection, type Health, type Status } from "../lib/api";
import { DEFAULT_URL, isTauri, readLocalGary } from "../lib/settings";
import { part } from "../lib/parts";

type Result =
  | { kind: "idle" }
  | { kind: "busy" }
  | { kind: "ok"; health: Health; status: Status }
  | { kind: "bad"; error: ApiError };

function help(error: ApiError): string {
  switch (error.kind) {
    case "down":
      return "Is gary serve running? Start it with gary serve on that machine, and check the address, the port and any tunnel or VPN in between.";
    case "unauthorized":
      return "The token is in serve.token in Gary's home (~/.gary/serve.token) on the machine that runs gary serve.";
    case "version":
      return "Update Gary on the server and restart gary serve, then test again.";
    case "bad_url":
      return "Use an address like http://127.0.0.1:7317.";
    default:
      return "";
  }
}

export function ConnectionForm({
  initial,
  onConnected,
  submitLabel = "Connect",
}: {
  initial: Connection | null;
  onConnected: (connection: Connection, health: Health, status: Status) => void;
  submitLabel?: string;
}) {
  const [url, setUrl] = useState(initial?.url ?? DEFAULT_URL);
  const [token, setToken] = useState(initial?.token ?? "");
  const [show, setShow] = useState(false);
  const [result, setResult] = useState<Result>({ kind: "idle" });
  const [localNote, setLocalNote] = useState<string | null>(null);

  const test = async (): Promise<Result> => {
    setResult({ kind: "busy" });
    let outcome: Result;
    try {
      const client = new GaryClient({ url, token });
      const { health, status } = await client.check(AbortSignal.timeout(8000));
      outcome = { kind: "ok", health, status };
    } catch (error) {
      outcome = {
        kind: "bad",
        error: error instanceof ApiError ? error : new ApiError("down", String(error)),
      };
    }
    setResult(outcome);
    return outcome;
  };

  const connect = async () => {
    const outcome = await test();
    if (outcome.kind === "ok") onConnected({ url, token: token.trim() }, outcome.health, outcome.status);
  };

  const useLocal = async () => {
    const local = await readLocalGary();
    if (!local) {
      setLocalNote("No Gary home with a serve.token was found on this machine.");
      return;
    }
    setToken(local.token);
    if (local.url) setUrl(local.url);
    setLocalNote("Read the token from this machine's Gary.");
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void connect();
      }}
    >
      <div className="field">
        <label htmlFor="url">Server address</label>
        <div className="inp">
          <input
            id="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            spellCheck={false}
            autoComplete="off"
            placeholder={DEFAULT_URL}
          />
        </div>
        <span className="hint">Where gary serve listens. Port 7317 unless you changed it.</span>
      </div>
      <div className="field">
        <label htmlFor="token">Token</label>
        <div className="inp">
          <input
            id="token"
            type={show ? "text" : "password"}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            spellCheck={false}
            autoComplete="off"
            placeholder="From ~/.gary/serve.token"
          />
          <button type="button" onClick={() => setShow(!show)} aria-label={show ? "Hide token" : "Show token"}>
            <Icon name="eye" small />
          </button>
        </div>
        {localNote && <span className="hint">{localNote}</span>}
      </div>
      <div className="btns">
        {isTauri() && (
          <button type="button" {...part("button")} className="ab" onClick={() => void useLocal()}>
            <Icon name="key" small />
            Use this machine's Gary
          </button>
        )}
        <span className="grow" />
        <button type="button" {...part("button")} className="ab" onClick={() => void test()} disabled={result.kind === "busy"}>
          Test
        </button>
        <button type="submit" {...part("button", "button-primary")} className="gen" disabled={result.kind === "busy" || !token.trim()}>
          <Icon name="arrow" small />
          {submitLabel}
        </button>
      </div>
      {result.kind !== "idle" && (
        <div className={`result ${result.kind}`} data-testid="connect-result" role="status">
          {result.kind === "busy" && (
            <>
              <Spinner />
              <div>Asking {url} …</div>
            </>
          )}
          {result.kind === "ok" && (
            <>
              <i className="okd dot" />
              <div>
                Gary {result.health.version} answers.
                <p>
                  {Object.keys(result.status.mcp.servers).length} MCP servers ·{" "}
                  {result.status.skills} skills · memory {result.status.memory ? "on" : "off"} ·
                  default model {result.status.model}
                </p>
              </div>
            </>
          )}
          {result.kind === "bad" && (
            <>
              <i className="errd dot" />
              <div>
                {result.error.message}
                {help(result.error) && <p>{help(result.error)}</p>}
              </div>
            </>
          )}
        </div>
      )}
    </form>
  );
}
