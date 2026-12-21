"""``gary update``: install the newest Gary from GitHub, then bring the rest along.

    gary update            update to the newest commit on main, if there is one
    gary update --check    only say whether there is one
    gary update --ref X    update (or go back) to a branch, tag or commit
    gary update --rollback put back the Gary, config.toml and gary.db of the last update's backup

Gary is a ``uv tool`` install. Running the installer again is not enough: uv keeps a build per
version, and the version only changes now and then, so the old code could stay. This installs
the exact commit (its own archive address, so nothing cached is reused), keeps the extras and
``--with`` packages the install had, reinstalls the memory engine when it changed, and restarts
``gary serve`` when it runs as a service. Which commit is installed is kept next to the install
(``gary-install.json``), and ``gary --version`` shows it.

The next start of ``gary serve`` migrates the database, so before it installs anything the update
backs up ``config.toml`` and ``gary.db`` into ``backups/update-<time>-<old commit>/`` in the Gary
home (the database with SQLite's backup API, safe while gary serve writes to it), and keeps the
last ``KEEP_BACKUPS`` of them. After restarting the service it waits for ``/v1/health``; when the
new Gary does not answer, it stops the service, installs the old commit again, puts the backup
back and starts it, and says so. Without a service nothing is restarted or checked, and
``gary update --rollback`` does the same by hand.

An install from a local checkout (a developer's) is left alone: update the checkout instead.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gary.strings import t

REPO = os.environ.get("GARY_REPO", "TheSolyboy/gary")
PACKAGE = "gary-agent"
STAMP = "gary-install.json"
SESSION_MARK = "GARY_SESSION_ID"  # set for commands Gary itself runs (gary.sandbox)
BACKUPS = "backups"  # the folder in the Gary home that holds the update backups
BACKUP_PREFIX = "update-"
KEEP_BACKUPS = 3
BACKUP_NOTE = "backup.json"  # in each backup: the commit it was taken from, and the one after
HEALTH_WAIT = 90.0  # seconds a restarted gary serve has to answer /v1/health
HEALTH_STEADY = 3.0  # and it must still answer this long after, not have crashed on its way


@dataclass
class Commit:
    sha: str
    date: str  # YYYY-MM-DD
    subject: str

    @property
    def short(self) -> str:
        return self.sha[:7]


class UpdateError(Exception):
    pass


# where things are ------------------------------------------------------------------------------


def tool_dir() -> Path:
    """The uv tool environment Gary runs in (where its receipt and the stamp live)."""
    return Path(sys.prefix)


def installed_commit(folder: Path | None = None) -> dict[str, Any] | None:
    try:
        data = json.loads(((folder or tool_dir()) / STAMP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("commit") else None


def write_stamp(commit: Commit, folder: Path | None = None) -> None:
    (folder or tool_dir()).joinpath(STAMP).write_text(
        json.dumps({"commit": commit.sha, "date": commit.date, "installed_at": int(time.time())}),
        encoding="utf-8",
    )


def version_note() -> str:
    """`` (abc1234, 2026-12-02)`` for ``gary --version`` when the commit is known."""
    stamp = installed_commit()
    if not stamp:
        return ""
    return f" ({str(stamp['commit'])[:7]}, {stamp.get('date', '?')})"


def read_receipt(folder: Path | None = None) -> dict[str, Any]:
    try:
        with ((folder or tool_dir()) / "uv-receipt.toml").open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def install_args(receipt: dict[str, Any], source: str) -> list[str]:
    """The arguments for ``uv tool install`` that put ``source`` in with what the install had:
    Gary's extras and the packages added with ``--with``."""
    requirements = receipt.get("tool", {}).get("requirements", [])
    extras: list[str] = []
    withs: list[str] = []
    for req in requirements:
        name = str(req.get("name", ""))
        if name == PACKAGE:
            extras = [str(e) for e in req.get("extras", [])]
            continue
        spec = str(req.get("specifier", ""))
        if req.get("url"):
            withs.append(f"{name} @ {req['url']}")
        elif req.get("git") or req.get("directory") or req.get("path"):
            withs.append(str(req.get("git") or req.get("directory") or req.get("path")))
        else:
            withs.append(f"{name}{spec}")
    target = f"{PACKAGE}[{','.join(extras)}] @ {source}" if extras else source
    args = [
        "tool",
        "install",
        "--quiet",
        "--force",
        "--reinstall-package",
        PACKAGE,
        "--python",
        "3.12",
        target,
    ]
    for extra in withs:
        args += ["--with", extra]
    return args


def local_checkout(receipt: dict[str, Any]) -> str | None:
    """The folder Gary was installed from, when it is a local checkout."""
    for req in receipt.get("tool", {}).get("requirements", []):
        if req.get("name") == PACKAGE and (req.get("directory") or req.get("path")):
            return str(req.get("directory") or req.get("path"))
    return None


# GitHub ----------------------------------------------------------------------------------------


def _get(url: str) -> Any:
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "gary-update"}
    )
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise UpdateError(t("update.github_failed", status=exc.code, url=url)) from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise UpdateError(t("update.github_down", error=exc)) from exc


def _commit(data: dict[str, Any]) -> Commit:
    info = data.get("commit", {})
    return Commit(
        sha=str(data["sha"]),
        date=str(info.get("committer", {}).get("date", ""))[:10],
        subject=str(info.get("message", "")).split("\n", 1)[0],
    )


def latest(ref: str = "main") -> Commit:
    return _commit(_get(f"https://api.github.com/repos/{REPO}/commits/{ref}"))


def changes(old: str, new: str) -> tuple[list[Commit], list[str]] | None:
    """The commits and changed files from ``old`` to ``new``, or None when GitHub can't say."""
    try:
        data = _get(f"https://api.github.com/repos/{REPO}/compare/{old}...{new}")
    except UpdateError:
        return None
    commits = [_commit(c) for c in data.get("commits", [])]
    files = [str(f.get("filename", "")) for f in data.get("files", [])]
    return commits, files


# the rest that comes along ---------------------------------------------------------------------


def service_kind() -> str | None:
    if sys.platform.startswith("linux"):
        unit = Path.home() / ".config/systemd/user/gary.service"
        return "systemd" if unit.is_file() and shutil.which("systemctl") else None
    if sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents/agent.gary.serve.plist"
        return "launchd" if plist.is_file() else None
    return None


def restart_service(kind: str) -> None:
    if kind == "systemd":
        step = ["systemctl", "--user", "restart", "gary.service"]
    else:
        step = ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/agent.gary.serve"]
    done = subprocess.run(step, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise UpdateError(t("update.restart_failed", error=(done.stderr or "").strip()[:200]))


def find_uv() -> str:
    uv = shutil.which("uv")
    if uv:
        return uv
    for folder in (Path.home() / ".local/bin", Path.home() / ".cargo/bin"):
        if (folder / "uv").is_file():
            return str(folder / "uv")
    raise UpdateError(t("update.no_uv"))


def new_gary() -> str:
    """The ``gary`` the install just put in place (the running one is still the old code)."""
    return shutil.which("gary") or str(Path.home() / ".local/bin/gary")


def stop_service(kind: str) -> None:
    """Stop the service for a rollback (a failure is not fatal: it may not be running)."""
    if kind == "systemd":
        step = ["systemctl", "--user", "stop", "gary.service"]
    else:
        step = ["launchctl", "bootout", f"gui/{os.getuid()}/agent.gary.serve"]
    subprocess.run(step, capture_output=True, text=True, check=False)


def start_service(kind: str) -> None:
    if kind == "systemd":
        step = ["systemctl", "--user", "start", "gary.service"]
    else:
        plist = Path.home() / "Library/LaunchAgents/agent.gary.serve.plist"
        step = ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)]
    subprocess.run(step, capture_output=True, text=True, check=False)


# the backup and the way back -------------------------------------------------------------------


def gary_home() -> Path:
    from gary.config import gary_home as home

    return home()


def serve_url(home: Path) -> str:
    """Where this Gary's gary serve answers, from [serve] in config.toml (not the whole config:
    a config the new version cannot read must not stop the check)."""
    from gary.config import DEFAULT_SERVE_PORT

    try:
        with (home / "config.toml").open("rb") as handle:
            serve = tomllib.load(handle).get("serve", {})
    except (OSError, tomllib.TOMLDecodeError):
        serve = {}
    host = str(serve.get("host") or "127.0.0.1")
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{int(serve.get('port') or DEFAULT_SERVE_PORT)}"


def _copy_db(source: Path, target: Path) -> None:
    """Copy a SQLite database with SQLite's backup API: a consistent copy even while another
    process writes to it, where a file copy can catch it half written (and miss the WAL)."""
    src = sqlite3.connect(source)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def backup_home(
    home: Path, old: str | None, new: str, *, old_date: str = "", now: float | None = None
) -> Path:
    """Back up config.toml and gary.db before an update; keep the newest ``KEEP_BACKUPS``.
    ``old``: the commit installed now (with ``old_date``), which a rollback installs again."""
    when = time.strftime("%Y%m%d-%H%M%S", time.localtime(now if now is not None else time.time()))
    root = home / BACKUPS
    name = f"{BACKUP_PREFIX}{when}-{(old or 'unknown')[:7]}"
    folder = root / name
    count = 1
    while folder.exists():
        count += 1
        folder = root / f"{name}-{count}"
    folder.mkdir(parents=True)
    try:
        if (home / "config.toml").is_file():
            shutil.copy2(home / "config.toml", folder / "config.toml")
        if (home / "gary.db").is_file():
            _copy_db(home / "gary.db", folder / "gary.db")
    except (OSError, sqlite3.Error) as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise UpdateError(t("update.backup_failed", error=exc)) from exc
    created = int(now if now is not None else time.time())
    note = {"from": old, "date": old_date, "to": new, "created": created}
    (folder / BACKUP_NOTE).write_text(json.dumps(note), encoding="utf-8")
    for stale in backups(home)[:-KEEP_BACKUPS]:
        shutil.rmtree(stale, ignore_errors=True)
    return folder


def backups(home: Path) -> list[Path]:
    """The update backups, oldest first (their names start with the time they were taken)."""
    root = home / BACKUPS
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith(BACKUP_PREFIX))


def restore_home(home: Path, folder: Path) -> None:
    """Put a backup's config.toml and gary.db back (gary serve stopped)."""
    if (folder / "config.toml").is_file():
        shutil.copy2(folder / "config.toml", home / "config.toml")
    if (folder / "gary.db").is_file():
        _copy_db(folder / "gary.db", home / "gary.db")


def answers(url: str) -> bool:
    """Whether a gary serve answers ``/v1/health`` at ``url``."""
    try:
        with urllib.request.urlopen(f"{url}/v1/health", timeout=3) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError, AttributeError):
        return False


def wait_healthy(url: str, *, wait: float = HEALTH_WAIT, steady: float = HEALTH_STEADY) -> bool:
    """Whether the restarted gary serve answers within ``wait`` seconds, and still does
    ``steady`` seconds later (a start that fails after a first answer is a failed start)."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if answers(url):
            time.sleep(steady)
            if answers(url):
                return True
        time.sleep(1.0)
    return False


def install(uv: str, receipt: dict[str, Any], sha: str) -> None:
    source = f"https://github.com/{REPO}/archive/{sha}.tar.gz"
    done = subprocess.run([uv, *install_args(receipt, source)], check=False)
    if done.returncode != 0:
        raise UpdateError(t("update.install_failed", code=done.returncode))


def roll_back(
    folder: Path, receipt: dict[str, Any], uv: str, kind: str | None, *, home: Path
) -> bool:
    """Put the Gary of a backup back: stop gary serve, install the commit the backup was taken
    from, restore its config.toml and gary.db, and start it again. Answers whether gary serve
    answers afterwards (True when there is no service to check)."""
    try:
        note = json.loads((folder / BACKUP_NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        note = {}
    old = str(note.get("from") or "")
    if kind:
        stop_service(kind)
    if old:
        print(t("update.rolling_back", commit=old[:7]))
        install(uv, receipt, old)
        write_stamp(Commit(old, str(note.get("date") or ""), ""))
    else:
        print(t("update.rollback_unknown"), file=sys.stderr)
    restore_home(home, folder)
    print(t("update.restored", path=folder))
    if not kind:
        return True
    start_service(kind)
    return wait_healthy(serve_url(home))


# the command -----------------------------------------------------------------------------------


def update_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="gary update", description=t("update.about"))
    parser.add_argument("--check", action="store_true", help=t("update.check_help"))
    parser.add_argument("--ref", default="main", help=t("update.ref_help"))
    parser.add_argument("--rollback", action="store_true", help=t("update.rollback_help"))
    # the installer's own step: record which commit it just installed
    parser.add_argument("--stamp", metavar="SHA", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.stamp:
            write_stamp(latest(args.stamp))
            return 0
        if args.rollback:
            return _rollback()
        return _update(args.check, args.ref)
    except UpdateError as exc:
        print(t("update.failed", error=exc), file=sys.stderr)
        return 1


def _update(check: bool, ref: str) -> int:
    receipt = read_receipt()
    checkout = local_checkout(receipt)
    stamp = installed_commit()
    current = str(stamp["commit"]) if stamp else None
    target = latest(ref)

    if current == target.sha:
        print(t("update.current", commit=target.short, date=target.date))
        return 0
    if check:
        print(
            t("update.available", commit=target.short, date=target.date, subject=target.subject)
            if current
            else t("update.unknown_current", commit=target.short, date=target.date)
        )
        return 0
    if checkout:
        print(t("update.checkout", path=checkout), file=sys.stderr)
        return 1
    if os.environ.get(SESSION_MARK):
        # the restart at the end would stop the Gary that runs this very command
        print(t("update.inside_gary"), file=sys.stderr)
        return 1

    diff = changes(current, target.sha) if current else None
    uv = find_uv()
    # before anything changes: the next start migrates the database
    home = gary_home()
    folder = backup_home(home, current, target.sha, old_date=str((stamp or {}).get("date", "")))
    print(t("update.backup", path=folder))
    print(t("update.installing", commit=target.short, date=target.date))
    install(uv, receipt, target.sha)
    write_stamp(target)

    # the memory engine: reinstalled when its code changed (or when that can't be told)
    memory_changed = diff is None or any(f.startswith("memory/") for f in diff[1])
    from gary.config import load_config
    from gary.memory.service import MemoryService

    service = MemoryService(load_config())
    engine = service.executable.is_file() and not service.settings.command
    if engine and memory_changed:
        print(t("update.memory"))
        subprocess.run([new_gary(), "memory", "stop"], check=False, capture_output=True)
        step = subprocess.run([new_gary(), "memory", "install", "--upgrade"], check=False)
        if step.returncode != 0:
            print(t("update.memory_failed"), file=sys.stderr)

    kind = service_kind()
    if kind:
        url = serve_url(home)
        try:
            restart_service(kind)
            print(t("update.waiting", url=url))
            healthy = wait_healthy(url)
        except UpdateError as exc:
            print(exc, file=sys.stderr)
            healthy = False
        if not healthy:
            print(t("update.no_answer", commit=target.short), file=sys.stderr)
            if roll_back(folder, receipt, uv, kind, home=home):
                print(t("update.rolled_back", commit=(current or "?")[:7], path=folder))
            else:
                print(t("update.rollback_no_answer", path=folder), file=sys.stderr)
            return 1
        print(t("update.restarted"))
    else:
        print(t("update.restart_yourself"))

    if diff and diff[0]:
        print(t("update.done_from", old=current[:7], new=target.short, count=len(diff[0])))
        for commit in diff[0][-12:]:
            print(f"  {commit.short} {commit.subject[:90]}")
    else:
        print(t("update.done", new=target.short, date=target.date))
    return 0


def _rollback() -> int:
    """``gary update --rollback``: the newest backup back, by hand."""
    if os.environ.get(SESSION_MARK):
        print(t("update.inside_gary"), file=sys.stderr)
        return 1
    home = gary_home()
    found = backups(home)
    if not found:
        print(t("update.no_backup", path=home / BACKUPS), file=sys.stderr)
        return 1
    receipt = read_receipt()
    checkout = local_checkout(receipt)
    if checkout:
        print(t("update.checkout", path=checkout), file=sys.stderr)
        return 1
    kind = service_kind()
    if roll_back(found[-1], receipt, find_uv(), kind, home=home):
        print(t("update.rollback_done" if kind else "update.rollback_restart", path=found[-1]))
        return 0
    print(t("update.rollback_no_answer", path=found[-1]), file=sys.stderr)
    return 1
