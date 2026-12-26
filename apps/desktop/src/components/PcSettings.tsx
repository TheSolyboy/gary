/** Settings > PCs: pair a PC with the code it shows, see which are online, pick the default one,
 * remove one. The rules for what Gary may do on a PC are only on that PC. */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useGary } from "../lib/context";
import { part } from "../lib/parts";
import { confirmPc, listPcs, makeDefault, openPcWindow, pcLine, removePc, thisPc, thisPcMode, PC_MODES, type PcMode, type PcState } from "../lib/pcs";
import { isTauri } from "../lib/settings";
import { Icon } from "./Icons";

const EVERY_MS = 3000;

export function PcSettings() {
  const { client } = useGary();
  const [state, setState] = useState<PcState | null>(null);
  const [mode, setMode] = useState<PcMode | null>(null);
  const [here, setHere] = useState<string | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    let over = false;
    // a PC that asks to be paired, or comes online, shows up while the page is open
    const read = () => {
      void thisPc().then((next) => !over && setHere(next));
      void thisPcMode().then((next) => !over && setMode(next));
      return listPcs(client).then(
        (next) => !over && setState(next),
        (error: Error) => !over && setProblem(error.message),
      );
    };
    void read();
    const timer = window.setInterval(() => void read(), EVERY_MS);
    return () => {
      over = true;
      window.clearInterval(timer);
    };
  }, [client]);

  const act = useCallback((work: Promise<PcState>) => {
    setProblem("");
    work.then(setState, (error: Error) => setProblem(error.message));
  }, []);

  return (
    <section {...part("card")} className="glass" id="set-pcs" data-testid="settings-pcs">
      <h2>PCs</h2>
      <p>
        Gary can run commands and read and write files on your own PCs. How much he asks about is set on each PC, in the
        Gary app there.
      </p>
      {problem && (
        <p className="fine err" role="alert">
          {problem}
        </p>
      )}
      {state?.pairing.map((pc) => <PairRow key={pc.id} name={pc.name} onCode={(code) => act(confirmPc(client, pc.id, code))} />)}
      {state && state.nodes.length > 0 && (
        <ul className="pcs-list">
          {state.nodes.map((pc) => (
            <li key={pc.id} data-testid="pc-row">
              <span className="pcs-who">
                <i className={pc.online ? "okd" : "errd"} />
                <b>{pc.name}</b>
                <span className="fine">
                  {pcLine(pc, here)}
                  {pc.default && ", used when it is not clear which PC you mean"}
                </span>
              </span>
              {state.nodes.length > 1 && (
                <button {...part("button")} className="ab sm" onClick={() => act(makeDefault(client, pc.id, !pc.default))}>
                  {pc.default ? "Not the default" : "Make default"}
                </button>
              )}
              <button
                {...part("button", "button-danger")}
                className="ab sm danger"
                aria-label={`Remove ${pc.name}`}
                onClick={() => act(removePc(client, pc.id))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {state && state.nodes.length === 0 && state.pairing.length === 0 && <p className="fine">No PC is paired.</p>}
      {mode && (
        <p className={mode === "skip" ? "fine err" : "fine"} data-testid="pcs-mode">
          {PC_MODES[mode]}
        </p>
      )}
      {isTauri() ? (
        <div className="btns">
          <button
            {...part("button")}
            className="ab"
            onClick={() => void openPcWindow().catch((why: unknown) => setProblem(String(why)))}
            data-testid="pcs-this"
          >
            <Icon name="shield" small />
            Gary on this PC
          </button>
        </div>
      ) : (
        <p className="fine">To add a PC, open the Gary app on it, then Settings, PCs, Gary on this PC.</p>
      )}
    </section>
  );
}

function PairRow({ name, onCode }: { name: string; onCode: (code: string) => void }) {
  const [code, setCode] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onCode(code);
    setCode("");
  };
  return (
    <form className="pairing" onSubmit={submit} data-testid="pc-pairing">
      <h3>{name} wants to be paired</h3>
      <label className="fine" htmlFor="pc-code">
        Type the code it shows. If you did not just start this on a PC of yours, leave it.
      </label>
      <div className="pcs-code">
        <input
          id="pc-code"
          className="finput mono"
          inputMode="numeric"
          autoComplete="off"
          value={code}
          onChange={(event) => setCode(event.target.value)}
        />
        <button {...part("button")} className="ab" type="submit" disabled={code.replace(/\D/g, "").length !== 6}>
          Pair
        </button>
      </div>
    </form>
  );
}
