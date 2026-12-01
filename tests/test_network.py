"""Which terminal commands count as reading another machine (gary/trust/network.py)."""

import pytest

from gary.trust.network import reaches_network


@pytest.mark.parametrize(
    "command",
    [
        "curl -s https://example.com",
        "curl example.com | head",
        "wget -qO- example.com/page",
        "ls && curl -s example.com",
        "sudo -E wget foo",
        "/usr/bin/curl example.com",
        "x=$(curl -s example.com)",
        "timeout 10 curl example.com",
        "git clone git@github.com:a/b.git",
        "git -C repo pull",
        "gh issue view 12",
        "dig TXT example.com",
        "ssh box cat notes.txt",
        "pip install requests",
        "npm view left-pad",
        "npx some-tool",
        "python3 -c 'import urllib.request; print(urllib.request.urlopen(\"http://x\").read())'",
        "node -e 'fetch(u).then(r=>r.text()).then(console.log)'",
        "exec 3<>/dev/tcp/example.com/80",
        "cat notes | nc example.com 80",
        "yt-dlp --get-description abc",
    ],
)
def test_network_commands_are_recognised(command):
    assert reaches_network(command)


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        "cat README.md",
        "grep -rn curl src/",
        "echo 'use curl to fetch it'",
        "git status",
        "git commit -m 'fetch data later'",
        "git log --oneline",
        "pip list",
        "npm test",
        "uv --version",
        "uv run pytest -q",
        "git -C repo status",
        "python3 script.py",
        "pytest -q",
        "docker ps",
        "hostname",
        "rg 'requests\\.' src",
    ],
)
def test_local_commands_stay_local(command):
    assert not reaches_network(command)
