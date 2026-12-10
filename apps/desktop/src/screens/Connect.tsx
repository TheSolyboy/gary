/** First start (and after a lost token): where is Gary, and what is the token. */

import { Backdrop } from "../components/Shell";
import { Quiff } from "../components/Quiff";
import type { QuiffState } from "../lib/quiff";

const BRAND: QuiffState[] = ["idle"];
import type { Connection, Health, Status } from "../lib/api";
import { ConnectionForm } from "./ConnectionForm";
import { part } from "../lib/parts";

export function Connect({
  initial,
  reason,
  onConnected,
}: {
  initial: Connection | null;
  reason?: string | null;
  onConnected: (connection: Connection, health: Health, status: Status) => void;
}) {
  return (
    <div className="connect">
      <Backdrop />
      <div {...part("card")} className="card glass" data-testid="connect">
        <div className="brand">
          <div className="wsl quiffy">
            <Quiff state="idle" size="full" scale={2} states={BRAND} title="Gary" />
          </div>
          <div>
            <b>Gary</b>
            <span>Desktop</span>
          </div>
        </div>
        <h1>Connect to Gary</h1>
        <p className="lead">
          This app is a window on gary serve, running on your server or on this machine. Give it
          the address and the token, and it remembers them.
        </p>
        {reason && <div className="banner err">{reason}</div>}
        <ConnectionForm initial={initial} onConnected={onConnected} />
      </div>
    </div>
  );
}
