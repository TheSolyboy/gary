"""``gary vault``: the Vault from the terminal. Through ``gary serve`` when it runs (so its
unlock is the daemon's), on the database directly when it doesn't. Values are never printed;
passphrases are read with a hidden prompt.

    gary vault                      state and item names
    gary vault setup [--auto]       create it (asks for a passphrase twice)
    gary vault unlock | lock
    gary vault import FILE [--format chrome|1password|bitwarden]
    gary vault export FILE          an encrypted file that opens with the passphrase
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Any

from gary.config import load_config
from gary.strings import t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary vault", description="The Vault.")
    sub = parser.add_subparsers(dest="action")
    setup = sub.add_parser("setup", help="create the Vault")
    setup.add_argument("--auto", action="store_true", help="unlock by itself after a restart")
    sub.add_parser("unlock")
    sub.add_parser("lock")
    sub.add_parser("list")
    imp = sub.add_parser("import", help="logins from a password manager's CSV export")
    imp.add_argument("file")
    imp.add_argument("--format", choices=["chrome", "1password", "bitwarden"])
    exp = sub.add_parser("export", help="an encrypted copy of every item")
    exp.add_argument("file")
    return parser


class _Local:
    def __init__(self, config: Any) -> None:
        from gary.store import Store
        from gary.vault import Vault

        self.store = Store(config.db_path)
        self.vault = Vault(config.home, self.store.conn)
        self.vault.auto_unlock()

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        v, body = self.vault, body or {}
        if path == "":
            return v.status()
        if path == "items":
            return {"items": [i.public() for i in v.items()]}
        if path == "setup":
            v.setup(body["passphrase"], body.get("unlock", "passphrase"))
            return v.status()
        if path == "unlock":
            v.unlock(body["passphrase"])
            return v.status()
        if path == "lock":
            v.lock()
            return v.status()
        if path == "import":
            if v.state != "unlocked":
                v.unlock(getpass.getpass(t("vault.passphrase")))
            return v.import_csv(body["csv"], body.get("format"))
        if path == "export":
            return v.export(body["passphrase"])
        raise ValueError(path)


class _Remote:
    def __init__(self, base_url: str, token: str) -> None:
        import httpx2

        self.client = httpx2.Client(
            base_url=base_url, headers={"Authorization": f"Bearer {token}"}, timeout=60
        )

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        suffix = f"/{path}" if path else ""
        response = self.client.request(method, f"/v1/vault{suffix}", json=body)
        data = response.json() if response.content else {}
        if response.status_code >= 400:
            raise RuntimeError(str(data.get("error") or f"HTTP {response.status_code}"))
        return data


def vault_command(argv: list[str]) -> int:
    from gary.cli.backend import find_daemon
    from gary.cli.chat import vault_text
    from gary.vault import VaultError

    if os.environ.get("GARY_AGENT_CALL"):
        print("The Vault can't be used from a command Gary runs.", file=sys.stderr)
        return 1
    args = _parser().parse_args(argv)
    config = load_config()
    found = find_daemon(config)
    backend: Any = _Remote(*found) if found else _Local(config)
    try:
        action = args.action or "list"
        if action == "list":
            print(vault_text(backend.call("GET", ""), backend.call("GET", "items")))
        elif action == "setup":
            first = getpass.getpass("New Vault passphrase: ")
            if first != getpass.getpass("Again: "):
                print("The two passphrases differ. Nothing was set up.", file=sys.stderr)
                return 1
            mode = "auto" if args.auto else "passphrase"
            backend.call("POST", "setup", {"passphrase": first, "unlock": mode})
            print(t("vault.unlocked_now"))
        elif action == "unlock":
            backend.call("POST", "unlock", {"passphrase": getpass.getpass(t("vault.passphrase"))})
            print(t("vault.unlocked_now"))
        elif action == "lock":
            backend.call("POST", "lock")
            print(t("vault.locked_now"))
        elif action == "import":
            text = Path(args.file).read_text(encoding="utf-8")
            result = backend.call("POST", "import", {"csv": text, "format": args.format})
            print(
                f"Added {result['added']}, updated {result['updated']}, skipped "
                f"{result['skipped']}. Delete {args.file} now: it isn't encrypted."
            )
        elif action == "export":
            data = backend.call(
                "POST", "export", {"passphrase": getpass.getpass(t("vault.passphrase"))}
            )
            target = Path(args.file)
            target.write_text(json.dumps(data), encoding="utf-8")
            os.chmod(target, 0o600)
            print(f"Wrote {data['items']} items, encrypted, to {target}.")
    except (VaultError, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130
    return 0
