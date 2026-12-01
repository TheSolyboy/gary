"""``gary serve``: run the daemon in the foreground until it is told to stop."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys

from gary.cli.backend import find_daemon
from gary.config import load_config
from gary.server.info import TOKEN_FILE
from gary.strings import t


def serve_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gary serve")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)

    config = load_config()
    running = find_daemon(config)
    if running is not None:
        print(t("serve.already", url=running[0]), file=sys.stderr)
        return 1

    from gary.server.daemon import serve
    from gary.server.web import WEB_ROOT

    def ready(host: str, port: int) -> None:
        token_file = config.home / TOKEN_FILE
        print(t("serve.listening", host=host, port=port, token_file=token_file), flush=True)
        if config.serve_web and (WEB_ROOT / "index.html").is_file():
            shown = "127.0.0.1" if host in ("0.0.0.0", "::") else host
            print(t("serve.web", url=f"http://{shown}:{port}/"), flush=True)

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(config, host=args.host, port=args.port, on_ready=ready))
    print(t("serve.stopped"))
    return 0
