import { useMemo, useState } from "react";
import type { Connection } from "../lib/api";
import { onlyHere, pairingLink, pairingMatrix } from "../lib/pairing";
import { Icon } from "./Icons";
import { part } from "../lib/parts";

/**
 * Settings > Connection in the desktop app: a QR code the iPhone app scans to connect. Hidden
 * until asked for, because it holds the token. The address can be changed for the phone, which
 * cannot reach 127.0.0.1 on this machine.
 */
export function PairingCode({ connection }: { connection: Connection }) {
  const [shown, setShown] = useState(false);
  const [address, setAddress] = useState(connection.url);
  const link = pairingLink({ url: address, token: connection.token });
  const matrix = useMemo(() => (shown ? pairingMatrix(link) : []), [shown, link]);
  const size = matrix.length + 8; // a quiet zone of 4 modules on each side

  return (
    <div className="pairing" data-testid="pairing">
      <h3>Pair the iPhone app</h3>
      {!shown ? (
        <>
          <p className="fine">
            The code holds the address and the token. Show it only to your own phone.
          </p>
          <div className="btns">
            <button {...part("button")} className="ab" onClick={() => setShown(true)} data-testid="pairing-show">
              <Icon name="key" small />
              Show pairing code
            </button>
          </div>
        </>
      ) : (
        <>
          <label className="fine" htmlFor="pairing-address">
            Address the phone uses
          </label>
          <input
            id="pairing-address"
            className="mono"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            spellCheck={false}
            data-testid="pairing-address"
          />
          {onlyHere(address) && (
            <p className="fine" data-testid="pairing-local">
              The phone cannot reach this machine's own address. Use the address of a tunnel or of
              this machine on your network.
            </p>
          )}
          <svg
            className="pairing-qr"
            viewBox={`0 0 ${size} ${size}`}
            width={240}
            height={240}
            shapeRendering="crispEdges"
            role="img"
            aria-label="Pairing code for the iPhone app"
            data-testid="pairing-qr"
          >
            <rect width={size} height={size} fill="#fff" />
            {matrix.flatMap((row, y) =>
              row.map((dark, x) => (dark ? <rect key={`${x}.${y}`} x={x + 4} y={y + 4} width={1} height={1} fill="#111" /> : null)),
            )}
          </svg>
          <p className="fine">In the Gary app on the iPhone, tap Scan code, or point the Camera app at it.</p>
          <div className="btns">
            <button {...part("button")} className="ab" onClick={() => setShown(false)} data-testid="pairing-hide">
              <Icon name="x" small />
              Hide
            </button>
          </div>
        </>
      )}
    </div>
  );
}
