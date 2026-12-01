"""Which terminal commands bring outside content into a turn.

``web_fetch`` and MCP results are outside content by construction. A shell command can be too: it
can download a page, read an issue, query DNS or clone a repo, and whatever it prints is someone
else's words. A command that looks like it reaches the network makes the turn tainted (every later
side effect goes to the trust check) and its output is wrapped as data.

This is a recogniser, not a wall: a command that builds its URL from pieces in a script it wrote
earlier can slip past. The sandbox still keeps such a command away from Gary's keys, Vault and
config. Recognising too much only costs a trust check, so the list leans wide.
"""

from __future__ import annotations

import re

# Programs whose whole job is talking to other machines.
NETWORK_PROGRAMS = (
    "curl", "wget", "wget2", "aria2c", "axel", "http", "https", "httpie", "xh", "lynx", "w3m",
    "links", "elinks", "nc", "ncat", "netcat", "socat", "telnet", "ssh", "scp", "sftp", "ftp",
    "lftp", "rsync", "dig", "nslookup", "host", "whois", "yt-dlp", "youtube-dl", "gh", "glab",
    "hub", "openssl", "grpcurl", "websocat", "mosh", "smbclient", "tftp", "mail", "mutt",
    "himalaya", "gallery-dl", "svn", "hg",
)  # fmt: skip

# Subcommands that fetch for programs that mostly work locally.
NETWORK_SUBCOMMANDS = {
    "git": ("clone", "pull", "fetch", "ls-remote", "submodule", "remote", "archive"),
    "docker": ("pull", "login", "search"),
    "podman": ("pull", "login", "search"),
    "pip": ("install", "download", "index", "search"),
    "pip3": ("install", "download", "index", "search"),
    "uv": ("add", "pip", "tool"),
    "uvx": (),
    "npx": (),
    "pipx": ("install", "run"),
    "npm": ("install", "i", "add", "view", "info", "show", "search", "ci", "exec", "create"),
    "pnpm": ("install", "i", "add", "view", "info", "dlx", "create"),
    "yarn": ("add", "install", "info", "dlx", "create"),
    "bun": ("add", "install", "x", "create"),
    "cargo": ("install", "add", "search", "fetch"),
    "go": ("get", "install"),
    "apt": ("download", "source", "changelog"),
    "apt-get": ("download", "source", "changelog"),
    "brew": ("install", "info", "fetch"),
    "kubectl": (),
    "helm": (),
    "aws": (),
    "gcloud": (),
    "az": (),
    "flyctl": (),
    "vercel": (),
    "wrangler": (),
}

# Interpreters, when the code they are given talks to the network.
INTERPRETERS = ("python", "python3", "node", "deno", "bun", "ruby", "perl", "php", "pwsh")
NETWORK_CODE = re.compile(
    r"urllib|urlopen|requests\.|httpx|aiohttp|http\.client|socket|fetch\(|axios|"
    r"XMLHttpRequest|Net::HTTP|open-uri|LWP::|file_get_contents\(\s*['\"]https?|"
    r"Invoke-WebRequest|Invoke-RestMethod|websocket",
    re.IGNORECASE,
)

_URL = re.compile(r"\b(?:https?|ftps?|wss?|sftp|git|ssh)://", re.IGNORECASE)
_DEV_TCP = re.compile(r"/dev/(?:tcp|udp)/")
# The start of a command: the line start, a pipe or separator, a subshell, or a prefix like sudo.
_PREFIX = r"(?:sudo|exec|time|nohup|xargs|env|command|nice|timeout(?:\s+\S+)?|watch)"
_STARTS = (
    r"(?:^|[|;&(`\n]|\$\()\s*"
    r"(?:" + _PREFIX + r"\s+(?:-\S+\s+)*(?:\w+=\S*\s+)*)*"  # sudo -E, env X=1, timeout 10
    r"(?:\w+=\S*\s+)*(?:\S*/)?"  # X=1 curl, /usr/bin/curl
)


def _program(names: tuple[str, ...] | list[str]) -> re.Pattern[str]:
    return re.compile(
        _STARTS + r"(" + "|".join(re.escape(n) for n in names) + r")(?=[\s;|&)`]|$)",
        re.IGNORECASE | re.MULTILINE,
    )


_NETWORK_PROGRAM = _program(NETWORK_PROGRAMS)
_SUB_PROGRAM = _program(list(NETWORK_SUBCOMMANDS))
_INTERPRETER = _program(INTERPRETERS)


def reaches_network(command: str) -> bool:
    """Whether ``command`` looks like it reads something from another machine."""
    if not command:
        return False
    if _URL.search(command) or _DEV_TCP.search(command):
        return True
    if _NETWORK_PROGRAM.search(command):
        return True
    for match in _SUB_PROGRAM.finditer(command):
        program = match.group(1).lower()
        subs = NETWORK_SUBCOMMANDS.get(program, ())
        if not subs:
            return True  # every use of it talks to a remote service
        rest = command[match.end() :].split()
        # the subcommand, possibly after an option's value (git -C repo pull)
        words = [w.lower() for w in rest[:5] if not w.startswith("-")][:2]
        if any(word in subs for word in words):
            return True
    return bool(_INTERPRETER.search(command) and NETWORK_CODE.search(command))
