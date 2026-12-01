"""``gary artifacts``: the artifacts Gary made, from the terminal. Through ``gary serve`` when it
runs, on the database directly when it doesn't. They are looked at in the app or the web UI;
here they are listed, printed and saved to a file.

    gary artifacts [list] [--session ID] [-q TEXT]   newest first, pinned (*) on top
    gary artifacts show ID [--version N]            print its content
    gary artifacts export ID [PATH] [--version N]   save it to a file (its title as the name)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from gary.config import load_config
from gary.strings import t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary artifacts", description="Gary's artifacts.")
    sub = parser.add_subparsers(dest="action")
    listing = sub.add_parser("list", help="newest first")
    listing.add_argument("--session", default="")
    listing.add_argument("-q", "--query", default="")
    show = sub.add_parser("show", help="print one")
    show.add_argument("id")
    show.add_argument("--version", type=int)
    exp = sub.add_parser("export", help="save one to a file")
    exp.add_argument("id")
    exp.add_argument("path", nargs="?")
    exp.add_argument("--version", type=int)
    return parser


class _Local:
    def __init__(self, config: Any) -> None:
        from gary.artifacts import ArtifactStore
        from gary.store import Store

        self.store = Store(config.db_path)
        self.artifacts = ArtifactStore(self.store.conn)

    def list(self, session: str, query: str) -> list[dict[str, Any]]:
        found = self.artifacts.list(session=session, query=query)
        texts = self.artifacts.excerpts(found)
        return [{**a.public(), "excerpt": texts[a.id]} for a in found]

    def get(self, artifact_id: str, version: int | None) -> dict[str, Any]:
        artifact = self.artifacts.get(artifact_id)
        number, content = self.artifacts.content(artifact.id, version)
        return {**artifact.public(), "shown": number, "content": content}


class _Remote:
    def __init__(self, base_url: str, token: str) -> None:
        import httpx2

        self.client = httpx2.Client(
            base_url=base_url, headers={"Authorization": f"Bearer {token}"}, timeout=60
        )

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        response = self.client.get(path, params={k: v for k, v in params.items() if v})
        data = response.json() if response.content else {}
        if response.status_code >= 400:
            raise RuntimeError(str(data.get("error") or f"HTTP {response.status_code}"))
        return data

    def list(self, session: str, query: str) -> list[dict[str, Any]]:
        return list(self._get("/v1/artifacts", {"session": session, "q": query})["artifacts"])

    def get(self, artifact_id: str, version: int | None) -> dict[str, Any]:
        return self._get(f"/v1/artifacts/{artifact_id}", {"version": version})


def artifacts_command(argv: list[str]) -> int:
    from gary.artifacts import ArtifactError, file_name
    from gary.cli.backend import find_daemon
    from gary.cli.chat import artifacts_text

    args = _parser().parse_args(argv)
    config = load_config()
    found = find_daemon(config)
    backend: Any = _Remote(*found) if found else _Local(config)
    try:
        action = args.action or "list"
        if action == "list":
            items = backend.list(getattr(args, "session", ""), getattr(args, "query", ""))
            print(artifacts_text(items, t("artifacts.none")))
        elif action == "show":
            data = backend.get(args.id, args.version)
            sys.stdout.write(data["content"])
            if not data["content"].endswith("\n"):
                sys.stdout.write("\n")
        elif action == "export":
            data = backend.get(args.id, args.version)
            target = Path(args.path or file_name(data["title"], data["kind"], data["language"]))
            if target.is_dir():
                target = target / file_name(data["title"], data["kind"], data["language"])
            target.write_text(data["content"], encoding="utf-8")
            print(f"Wrote {data['id']} v{data['shown']} ({data['title']}) to {target}.")
    except (ArtifactError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
