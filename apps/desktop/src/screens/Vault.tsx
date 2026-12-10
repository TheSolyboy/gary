/**
 * Vault: logins, cards and secrets the server uses for Gary, which the model never sees.
 *
 * The list paints from the cache at once (metadata only: names, websites, last four digits) and
 * refreshes behind. Values are never in a list or in the cache: showing one takes the
 * passphrase every time, also while the Vault is unlocked.
 */

import { useMemo, useRef, useState } from "react";
import { Icon, Spinner } from "../components/Icons";
import { TopBar } from "../components/Shell";
import type { VaultItem, VaultState } from "../lib/api";
import { cacheKey, invalidate } from "../lib/cache";
import { useGary, type Route } from "../lib/context";
import { useCached } from "../lib/hooks";
import { ago } from "../lib/strings";
import { part } from "../lib/parts";

type Kind = VaultItem["type"];
type Mode = { kind: "view" } | { kind: "add"; type: Kind } | { kind: "edit" } | { kind: "import" };

/** Items filtered by a search over name, website, username and brand, sorted by name. */
export function filterVault(items: VaultItem[], q: string): VaultItem[] {
  const needle = q.trim().toLowerCase();
  return items
    .filter(
      (item) =>
        !needle ||
        `${item.name} ${item.origin} ${item.username} ${item.brand} ${item.type}`
          .toLowerCase()
          .includes(needle),
    )
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The one line under an item's name in the list. */
export function itemLine(item: VaultItem): string {
  if (item.type === "login") return item.origin.replace(/^https:\/\//, "") + (item.username ? ` · ${item.username}` : "");
  if (item.type === "card") return `${item.brand} ·· ${item.last4} · ${item.expiry}`;
  return `secret · terminal: ${item.terminal === "ask" ? "ask each session" : item.terminal}`;
}

export function Vault({ go }: { go: (route: Route) => void }) {
  const { client } = useGary();
  const [kick, setKick] = useState(0);
  const state = useCached(cacheKey(client, "vault"), () => client.vault(), [client, kick], 15_000, {
    persist: true,
  });
  const items = useCached(
    state.data && state.data.state !== "absent" ? cacheKey(client, "vault-items") : null,
    () => client.vaultItems(),
    [client, kick],
    30_000,
    { persist: true },
  );
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>({ kind: "view" });
  const list = useMemo(() => filterVault(items.data?.items ?? [], q), [items.data, q]);
  const item = list.find((i) => i.id === selected) ?? (mode.kind === "view" ? list[0] : undefined);

  const refresh = () => {
    invalidate(cacheKey(client, "vault"));
    invalidate(cacheKey(client, "vault-items"));
    setKick((k) => k + 1);
  };

  const vault = state.data;
  let body;
  if (vault && vault.enabled === false) {
    body = (
      <section {...part("card")} className="glass vpanel vsetup" data-testid="vault-off">
        <div className="foff">
          <span>
            <b>The Vault is off.</b> Turn it on to let Gary sign in and use secrets without seeing them.
          </span>
          <button
            {...part("button", "button-primary")} className="gen sm"
            onClick={() => void client.changeConfig({ security: { vault: true } }).then(refresh)}
            data-testid="vault-turn-on"
          >
            Turn it on
          </button>
        </div>
      </section>
    );
  } else if (!vault) {
    body = (
      <section {...part("card")} className="glass vpanel">
        {state.error ? <p className="fine err">{state.error.message}</p> : <Spinner />}
      </section>
    );
  } else if (vault.state === "absent") {
    body = <VaultSetup vault={vault} done={refresh} />;
  } else {
    body = (
      <div className="sgrid">
        <aside {...part("card")} className="slist glass" data-testid="vault-list">
          <label className="srch">
            <Icon name="search" small />
            <input
              value={q}
              placeholder="Search the Vault"
              aria-label="Search the Vault"
              onChange={(e) => setQ(e.target.value)}
            />
            <kbd className="mono">{items.data?.items.length ?? vault.items}</kbd>
          </label>
          <div className="vadd">
            <button {...part("button")} className="ab sm" onClick={() => setMode({ kind: "add", type: "login" })} data-testid="vault-add-login">
              <Icon name="plus" small /> Login
            </button>
            <button {...part("button")} className="ab sm" onClick={() => setMode({ kind: "add", type: "card" })} data-testid="vault-add-card">
              <Icon name="plus" small /> Card
            </button>
            <button {...part("button")} className="ab sm" onClick={() => setMode({ kind: "add", type: "secret" })} data-testid="vault-add-secret">
              <Icon name="plus" small /> Secret
            </button>
            <button {...part("button")} className="ab sm" onClick={() => setMode({ kind: "import" })} data-testid="vault-import">
              <Icon name="upload" small /> Import
            </button>
          </div>
          <div className="sscroll">
            {items.error && <div className="none">{items.error.message}</div>}
            {items.data && items.data.items.length === 0 && (
              <div className="none" data-testid="vault-empty">
                The Vault is empty. Fill it in any of these ways:
                <ul className="vways">
                  <li>
                    <button className="lnk" onClick={() => setMode({ kind: "import" })}>
                      Import passwords
                    </button>{" "}
                    from Chrome, 1Password or Bitwarden
                  </li>
                  <li>
                    <button className="lnk" onClick={() => setMode({ kind: "add", type: "login" })}>
                      Add a login
                    </button>{" "}
                    for a website, with its authenticator key
                  </li>
                  <li>
                    <button className="lnk" onClick={() => setMode({ kind: "add", type: "card" })}>
                      Add a card
                    </button>{" "}
                    (never its security code)
                  </li>
                  <li>
                    <button className="lnk" onClick={() => setMode({ kind: "add", type: "secret" })}>
                      Add a secret
                    </button>{" "}
                    such as an API key for commands
                  </li>
                </ul>
              </div>
            )}
            {items.data && items.data.items.length > 0 && list.length === 0 && (
              <div className="none">Nothing matches.</div>
            )}
            {list.map((entry) => (
              <button
                key={entry.id}
                className={`skrow vrow${entry.id === item?.id && mode.kind !== "add" && mode.kind !== "import" ? " sel" : ""}`}
                onClick={() => {
                  setSelected(entry.id);
                  setMode({ kind: "view" });
                }}
                data-testid="vault-row"
              >
                <span className="vico">
                  <Icon name={entry.type === "login" ? "key" : entry.type === "card" ? "card" : "lock"} small />
                </span>
                <span className="vtxt">
                  <b>{entry.name}</b>
                  <span>{itemLine(entry)}</span>
                </span>
              </button>
            ))}
          </div>
        </aside>
        <section {...part("card")} className="sread glass vpanel" data-testid="vault-detail">
          <VaultBar vault={vault} done={refresh} />
          {mode.kind === "add" && (
            <ItemForm
              type={mode.type}
              done={(made) => {
                refresh();
                if (made) setSelected(made.id);
                setMode({ kind: "view" });
              }}
              locked={vault.state !== "unlocked"}
            />
          )}
          {mode.kind === "edit" && item && (
            <ItemForm
              type={item.type}
              item={item}
              locked={vault.state !== "unlocked"}
              done={() => {
                refresh();
                setMode({ kind: "view" });
              }}
            />
          )}
          {mode.kind === "import" && (
            <ImportForm
              locked={vault.state !== "unlocked"}
              done={() => {
                refresh();
                setMode({ kind: "view" });
              }}
            />
          )}
          {mode.kind === "view" && item && (
            <ItemView
              item={item}
              edit={() => setMode({ kind: "edit" })}
              deleted={() => {
                setSelected(null);
                refresh();
              }}
              openSession={(id) => go({ name: "chat", id })}
            />
          )}
        </section>
      </div>
    );
  }

  return (
    <>
      <TopBar
        crumbs={
          <>
            <b>Vault</b>
            {vault && vault.state !== "absent" && (
              <span className={`chip ${vault.state === "unlocked" ? "ok" : "wait"}`} data-testid="vault-state">
                <Icon name="lock" small />
                {vault.state}
              </span>
            )}
          </>
        }
      />
      {body}
    </>
  );
}

/** The state line over the detail: lock now, or unlock with the passphrase. */
function VaultBar({ vault, done }: { vault: VaultState; done: () => void }) {
  const { client } = useGary();
  const [phrase, setPhrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (vault.state === "unlocked") {
    return (
      <div className="vbar">
        <span className="fine">
          Unlocked{vault.unlock === "auto" ? ", opens by itself after a restart" : ""}. The model only ever sees names.
        </span>
        <button
          {...part("button")} className="ab sm"
          onClick={() => void client.vaultPost("lock").then(done)}
          data-testid="vault-lock"
        >
          <Icon name="lock" small /> Lock now
        </button>
      </div>
    );
  }
  return (
    <form
      className="vbar"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        client
          .vaultPost("unlock", { passphrase: phrase })
          .then(() => {
            setPhrase("");
            done();
          })
          .catch((err: Error) => setError(err.message))
          .finally(() => setBusy(false));
      }}
    >
      <span className="fine">Locked. Gary can't sign in or use a secret until you unlock it.</span>
      <input
        type="password"
        value={phrase}
        autoComplete="current-password"
        placeholder="Passphrase"
        aria-label="Vault passphrase"
        onChange={(e) => setPhrase(e.target.value)}
        data-testid="vault-passphrase"
      />
      <button {...part("button", "button-primary")} className="gen sm" disabled={busy || !phrase} type="submit" data-testid="vault-unlock">
        Unlock
      </button>
      {error && <span className="fine err">{error}</span>}
    </form>
  );
}

function VaultSetup({ vault, done }: { vault: VaultState; done: () => void }) {
  const { client } = useGary();
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [auto, setAuto] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mismatch = second.length > 0 && first !== second;
  return (
    <section {...part("card")} className="glass vpanel vsetup" data-testid="vault-setup">
      <div className="qi">
        <Icon name="vault" />
      </div>
      <h2>Set up the Vault</h2>
      <p>
        Logins, cards and API keys Gary can use without ever seeing them. Gary's server fills them into a page or a
        command; the model only gets names.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          client
            .vaultPost("setup", { passphrase: first, unlock: auto ? "auto" : "passphrase" })
            .then(done)
            .catch((err: Error) => setError(err.message));
        }}
      >
        <label>
          Passphrase
          <input type="password" value={first} onChange={(e) => setFirst(e.target.value)} autoComplete="new-password" data-testid="vault-new-passphrase" />
        </label>
        <label>
          Again
          <input type="password" value={second} onChange={(e) => setSecond(e.target.value)} autoComplete="new-password" data-testid="vault-new-passphrase-2" />
        </label>
        {vault.auto_unlock_offered && (
          <label className="vcheck">
            <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
            Unlock by itself after a restart, so scheduled jobs can sign in
            <span className="sinfo" title="Keeps the key in a file only Gary can read. Commands Gary runs can't read it (the terminal sandbox).">
              <Icon name="info" small />
            </span>
          </label>
        )}
        <p className="fine">
          Showing a saved value always asks for this passphrase. Without it the Vault can't be opened: keep it somewhere safe.
        </p>
        {mismatch && <p className="fine err">The two passphrases differ.</p>}
        {error && <p className="fine err">{error}</p>}
        <button {...part("button", "button-primary")} className="gen" type="submit" disabled={first.length < 8 || first !== second} data-testid="vault-create">
          Create the Vault
        </button>
      </form>
    </section>
  );
}

function ItemView({
  item,
  edit,
  deleted,
  openSession,
}: {
  item: VaultItem;
  edit: () => void;
  deleted: () => void;
  openSession: (id: string) => void;
}) {
  const { client } = useGary();
  const [asking, setAsking] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [shown, setShown] = useState<Record<string, string> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const shownFor = useRef(item.id);
  if (shownFor.current !== item.id) {
    shownFor.current = item.id;
    if (shown) setShown(null);
    if (asking) setAsking(false);
  }
  const hidden = "••••••••••";
  const value = (key: string) => (shown && shown[key] ? shown[key] : hidden);
  return (
    <div className="sbody vitem" data-testid="vault-item">
      <header className="shead">
        <div className="qi">
          <Icon name={item.type === "login" ? "key" : item.type === "card" ? "card" : "lock"} />
        </div>
        <div>
          <h1>{item.name}</h1>
          <p>{itemLine(item)}</p>
        </div>
      </header>
      <div className="smeta">
        {item.type === "login" && (
          <>
            <Field label="Website" value={item.origin} />
            <Field label="Username" value={item.username || "none"} />
            <Field label="Password" value={value("password")} secret={!shown} />
            {item.has_totp && <Field label="Authenticator" value={shown?.code ? `${shown.code} (now)` : hidden} secret={!shown} />}
          </>
        )}
        {item.type === "card" && (
          <>
            <Field label="Cardholder" value={item.cardholder || "none"} />
            <Field label="Number" value={shown?.number ? shown.number : `•••• ${item.last4}`} secret={!shown} />
            <Field label="Expires" value={item.expiry} />
            <Field label="Security code" value="never stored: you type it when Gary pays" />
          </>
        )}
        {item.type === "secret" && (
          <>
            <Field label="Value" value={value("value")} secret={!shown} />
            <Field
              label="In commands"
              value={
                item.terminal === "ask"
                  ? `ask each session (GARY_SECRET_${item.name.toUpperCase().replace(/[^A-Z0-9]+/g, "_")})`
                  : item.terminal
              }
            />
          </>
        )}
        {item.note && <Field label="Note" value={item.note} />}
        <div className="kv">
          <span>Last used</span>
          <b className="mono">
            {item.last_used_at ? (
              <>
                {ago(item.last_used_at) === "now" ? "just now" : `${ago(item.last_used_at)} ago`}
                {item.last_used_session && (
                  <>
                    {" in "}
                    <button className="lnk" onClick={() => openSession(item.last_used_session!)}>
                      this chat
                    </button>
                  </>
                )}
              </>
            ) : (
              "never"
            )}
          </b>
        </div>
      </div>
      <div className="vactions">
        {!shown && !asking && (
          <button {...part("button")} className="ab" onClick={() => setAsking(true)} data-testid="vault-reveal">
            <Icon name="eye" small /> Show
          </button>
        )}
        {shown && (
          <>
            <button
              {...part("button")} className="ab"
              onClick={() => {
                const text = item.type === "card" ? shown.number : item.type === "login" ? shown.password : shown.value;
                if (text) void navigator.clipboard?.writeText(text);
              }}
              data-testid="vault-copy"
            >
              <Icon name="copy" small /> Copy
            </button>
            <button {...part("button")} className="ab" onClick={() => setShown(null)}>
              Hide
            </button>
          </>
        )}
        <button {...part("button")} className="ab" onClick={edit} data-testid="vault-edit">
          <Icon name="pen" small /> Edit
        </button>
        {!confirm ? (
          <button {...part("button", "button-danger")} className="ab danger" onClick={() => setConfirm(true)} data-testid="vault-delete">
            Delete
          </button>
        ) : (
          <span className="vconfirm">
            Delete {item.name} for good?
            <button
              {...part("button", "button-danger")} className="ab danger"
              onClick={() => void client.deleteVaultItem(item.id).then(deleted)}
              data-testid="vault-delete-yes"
            >
              Delete
            </button>
            <button {...part("button")} className="ab" onClick={() => setConfirm(false)}>
              Keep
            </button>
          </span>
        )}
      </div>
      {asking && !shown && (
        <form
          className="vbar"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            client
              .revealVaultItem(item.id, phrase)
              .then((values) => {
                setShown(values);
                setAsking(false);
                setPhrase("");
              })
              .catch((err: Error) => setError(err.message));
          }}
        >
          <span className="fine">Showing a value takes the passphrase, every time.</span>
          <input
            type="password"
            autoFocus
            value={phrase}
            placeholder="Passphrase"
            aria-label="Vault passphrase"
            onChange={(e) => setPhrase(e.target.value)}
            data-testid="vault-reveal-passphrase"
          />
          <button {...part("button", "button-primary")} className="gen sm" type="submit" disabled={!phrase} data-testid="vault-reveal-go">
            Show
          </button>
          {error && <span className="fine err">{error}</span>}
        </form>
      )}
    </div>
  );
}

function Field({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  return (
    <div className="kv">
      <span>{label}</span>
      <b className={`mono${secret ? " vhid" : ""}`}>{value}</b>
    </div>
  );
}

const TITLES: Record<Kind, string> = { login: "Login", card: "Card", secret: "Secret" };

function ItemForm({
  type,
  item,
  locked,
  done,
}: {
  type: Kind;
  item?: VaultItem;
  locked: boolean;
  done: (made?: VaultItem) => void;
}) {
  const { client } = useGary();
  const [fields, setFields] = useState<Record<string, string>>(() => ({
    name: item?.name ?? "",
    origin: item?.origin ?? "",
    username: item?.username ?? "",
    cardholder: item?.cardholder ?? "",
    expiry: item?.expiry ?? "",
    terminal: item?.terminal ?? "ask",
    note: item?.note ?? "",
  }));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (key: string) => (e: { target: { value: string } }) =>
    setFields((old) => ({ ...old, [key]: e.target.value }));
  const editing = !!item;
  const keep = editing ? "Leave empty to keep it" : "";
  return (
    <form
      className="vform"
      data-testid="vault-form"
      onSubmit={(e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        const body: Record<string, unknown> = { type, ...fields };
        for (const key of ["password", "totp", "number", "value"]) if (!fields[key]) delete body[key];
        const call = editing ? client.changeVaultItem(item!.id, body) : client.addVaultItem(body);
        call
          .then((made) => done(made))
          .catch((err: Error) => setError(err.message))
          .finally(() => {
            setBusy(false);
            // secret fields clear after every submit
            setFields((old) => ({ ...old, password: "", totp: "", number: "", value: "" }));
          });
      }}
    >
      <h2>
        {editing ? "Edit" : "New"} {TITLES[type].toLowerCase()}
      </h2>
      {locked && <p className="fine err">Unlock the Vault first: items are encrypted with its key.</p>}
      <label>
        Name
        <input value={fields.name} onChange={set("name")} placeholder={type === "login" ? "Work reports" : type === "card" ? "Visa" : "OpenAI key"} data-testid="vf-name" />
      </label>
      {type === "login" && (
        <>
          <label>
            Website
            <input value={fields.origin} onChange={set("origin")} placeholder="example.com or https://example.com" data-testid="vf-origin" />
          </label>
          <label>
            Username or email
            <input value={fields.username} onChange={set("username")} autoComplete="off" data-testid="vf-username" />
          </label>
          <label>
            Password
            <input type="password" value={fields.password ?? ""} onChange={set("password")} autoComplete="new-password" placeholder={keep} data-testid="vf-password" />
          </label>
          <label>
            Authenticator key
            <input type="password" value={fields.totp ?? ""} onChange={set("totp")} autoComplete="off" placeholder={keep || "otpauth:// link or setup key, optional"} data-testid="vf-totp" />
          </label>
        </>
      )}
      {type === "card" && (
        <>
          <label>
            Cardholder
            <input value={fields.cardholder} onChange={set("cardholder")} data-testid="vf-cardholder" />
          </label>
          <label>
            Number
            <input type="password" inputMode="numeric" value={fields.number ?? ""} onChange={set("number")} autoComplete="off" placeholder={keep} data-testid="vf-number" />
          </label>
          <label>
            Expires
            <input value={fields.expiry} onChange={set("expiry")} placeholder="MM/YY" data-testid="vf-expiry" />
          </label>
          <p className="fine">Gary never stores the security code. You type it when Gary pays, and it is used once.</p>
        </>
      )}
      {type === "secret" && (
        <>
          <label>
            Value
            <input type="password" value={fields.value ?? ""} onChange={set("value")} autoComplete="off" placeholder={keep} data-testid="vf-value" />
          </label>
          <label>
            In commands
            <select value={fields.terminal} onChange={set("terminal")} data-testid="vf-terminal">
              <option value="ask">Ask each session</option>
              <option value="always">Always allow</option>
              <option value="never">Never</option>
            </select>
          </label>
        </>
      )}
      <label>
        Note
        <input value={fields.note} onChange={set("note")} data-testid="vf-note" />
      </label>
      {error && <p className="fine err" data-testid="vault-form-error">{error}</p>}
      <div className="vactions">
        <button {...part("button", "button-primary")} className="gen" type="submit" disabled={busy || locked} data-testid="vf-save">
          Save
        </button>
        <button {...part("button")} className="ab" type="button" onClick={() => done()}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function ImportForm({ locked, done }: { locked: boolean; done: () => void }) {
  const { client } = useGary();
  const [format, setFormat] = useState("");
  const [result, setResult] = useState<{ added: number; updated: number; skipped: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <div className="vform" data-testid="vault-import-form">
      <h2>Import passwords</h2>
      <p className="fine">
        A CSV export from Chrome, 1Password or Bitwarden. Logins come in with their authenticator keys when the export
        has them; a login you already have gets the new password.
      </p>
      {locked && <p className="fine err">Unlock the Vault first.</p>}
      <label>
        Exported from
        <select value={format} onChange={(e) => setFormat(e.target.value)}>
          <option value="">Find out from the file</option>
          <option value="chrome">Chrome</option>
          <option value="1password">1Password</option>
          <option value="bitwarden">Bitwarden</option>
        </select>
      </label>
      <label className="vfile">
        <Icon name="upload" small /> Choose the CSV file
        <input
          type="file"
          accept=".csv,text/csv"
          disabled={locked || busy}
          data-testid="vault-import-file"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            setBusy(true);
            setError(null);
            void file
              .text()
              .then((csv) => client.vaultPost<{ added: number; updated: number; skipped: number }>("import", { csv, format: format || null }))
              .then((answer) => setResult(answer))
              .catch((err: Error) => setError(err.message))
              .finally(() => setBusy(false));
          }}
        />
      </label>
      {busy && <Spinner />}
      {result && (
        <p className="fine" data-testid="vault-import-result">
          Added {result.added}, updated {result.updated}, skipped {result.skipped}. <b>Delete the exported file now:</b> it isn't
          encrypted.
        </p>
      )}
      {error && <p className="fine err">{error}</p>}
      <div className="vactions">
        <button {...part("button")} className="ab" onClick={done}>
          {result ? "Done" : "Cancel"}
        </button>
      </div>
    </div>
  );
}
