"""Fail when a tracked file names something private: the maintainer's name, hostnames, home
paths, private projects, LAN addresses, an Apple team id.

The words themselves are not in this file, only the start of their SHA-256, so the guard does
not publish what it guards. Every word, email address and IPv4 address in every tracked text
file is hashed and looked up. Matches are reported by file and line only.

    uv run python scripts/check_private.py        # exit 1 on a match
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BLOCKED = frozenset(
    {
        "c14cdb19563cb1644772",
        "517244835523743dcba1",
        "d01e55beecdf2b93ec55",
        "46f708a604d35e525ff8",
        "597a6d8594933c5d44ce",
        "2c80d630bb72a5191c64",
        "2614c68da701d7e52a04",
        "fa4770899e6191d0488a",
        "c7982c990d33b34498c8",
        "95a9222a8a2e6e0f179c",
        "02450c91687fb5143ac4",
        "22379f95542383063b58",
        "7f409b1b3211c37499c9",
        "c67e83fcc6b280778a3a",
        "72cec9c515a8cda3c60c",
        "ab52da736f7e002071a7",
        "caf1555365bfaad8bb70",
        "2b0792717c5ad248d9e0",
        "1ee9a1981054809fb582",
    }
)

WORD = re.compile(r"[a-z0-9æøå]+")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def tokens(line: str) -> set[str]:
    low = line.lower()
    return set(WORD.findall(low)) | set(EMAIL.findall(low)) | set(IPV4.findall(low))


def tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout
    return [ROOT / name for name in out.decode().split("\0") if name]


def findings(files: list[Path]) -> list[str]:
    found = []
    for path in files:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary
        text = data.decode("utf-8", "replace")
        for number, line in enumerate(text.splitlines(), 1):
            if any(digest(token) in BLOCKED for token in tokens(line)):
                found.append(f"{path.relative_to(ROOT)}:{number}")
    return found


def main() -> int:
    found = findings(tracked_files())
    for place in found:
        print(f"private word at {place}")
    if found:
        print(f"{len(found)} line(s) name something private; rewrite them before pushing.")
        return 1
    print("no private words in tracked files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
