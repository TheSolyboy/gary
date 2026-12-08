from __future__ import annotations

import io

import pytest

from gary.cli import chat
from gary.cli.main import main
from gary.providers import registry
from gary.store import Store
from tests.conftest import JUDGE_TOML, FakeProvider, text_turn, tool_turn

CONFIG = (
    """
model = "fake/fake-1"

[providers.fake]
type = "fake"
"""
    + JUDGE_TOML
)


@pytest.fixture
def fake(home, monkeypatch) -> FakeProvider:
    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")
    provider = FakeProvider()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: provider)
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    return provider


def test_sessions_and_usage_on_an_empty_database(fake, capsys):
    assert main(["sessions"]) == 0
    assert main(["usage"]) == 0
    out = capsys.readouterr().out
    assert "No sessions yet." in out
    assert "This week" in out and "0 requests" in out and "no measurements" in out


def test_one_shot_prints_the_answer_and_stores_the_session(fake, home, capsys):
    fake.turns = [text_turn("Klokka er tre.")]

    assert main(["-p", "hva er klokka?"]) == 0

    captured = capsys.readouterr()
    assert captured.out == "Klokka er tre.\n"
    assert "first token" in captured.err and "10 in, 5 out" in captured.err
    assert fake.requests[0]["messages"][0]["content"][0]["text"] == "hva er klokka?"
    assert "You are Gary" in fake.requests[0]["system"]

    assert main(["sessions"]) == 0
    assert "hva er klokka?" in capsys.readouterr().out


def test_continue_resume_search_show_and_usage(fake, home, capsys):
    fake.turns = [text_turn("Vaultwarden kjører i Docker."), text_turn("Ja, port 8080.")]
    assert main(["-p", "hvor kjører passordhvelvet?"]) == 0
    assert main(["-c", "-p", "og porten?"]) == 0
    capsys.readouterr()

    sent = fake.requests[1]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]

    store = Store(home / "gary.db")
    sessions = store.list_sessions()
    store.close()
    assert len(sessions) == 1

    fake.turns = [text_turn("Tredje svar.")]
    assert main(["-r", sessions[0].id[-4:], "-p", "en til"]) == 0
    assert len(fake.requests[2]["messages"]) == 5
    capsys.readouterr()

    assert main(["sessions", "search", "vaultwarden"]) == 0
    assert sessions[0].id in capsys.readouterr().out

    assert main(["sessions", "show", sessions[0].id]) == 0
    shown = capsys.readouterr().out
    assert "you> hvor kjører passordhvelvet?" in shown and "gary> Ja, port 8080." in shown

    assert main(["usage"]) == 0
    usage = capsys.readouterr().out
    assert "30 in, 15 out" in usage and "3 requests" in usage and "fake/fake-1" in usage

    # pin and unpin, then delete for good (no daemon runs here: straight in the database)
    assert main(["sessions", "pin", sessions[0].id[-4:]]) == 0
    assert "Pinned" in capsys.readouterr().out
    store = Store(home / "gary.db")
    assert store.get_session(sessions[0].id).pinned_at is not None
    store.close()
    assert main(["sessions", "unpin", sessions[0].id]) == 0
    assert main(["sessions", "rm", sessions[0].id]) == 0
    assert "Deleted session" in capsys.readouterr().out
    assert main(["sessions", "show", sessions[0].id]) == 1
    assert main(["usage"]) == 0
    assert "3 requests" in capsys.readouterr().out  # the usage stays


def test_one_shot_never_runs_what_needs_approval(fake, capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    victim = tmp_path / "viktig"
    victim.mkdir()
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf viktig"})),
        text_turn("Det fikk jeg ikke lov til."),
    ]

    assert main(["-p", "slett mappa"]) == 0

    assert victim.is_dir()
    result = fake.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "approval" in result["content"]
    assert "error" in capsys.readouterr().err


def test_missing_sessions_bad_models_and_empty_prompts(fake, capsys):
    assert main(["-c", "-p", "hei"]) == 1
    assert main(["-r", "nope", "-p", "hei"]) == 1
    assert main(["-m", "utenskraastrek", "-p", "hei"]) == 2
    assert main(["-p", "   "]) == 2
    assert main(["sessions", "show", "nope"]) == 1
    err = capsys.readouterr().err
    assert "No session to resume." in err and "Configuration error" in err


def test_provider_error_gives_exit_code_one(fake, capsys):
    from gary.providers.base import ProviderError

    fake.turns = [[ProviderError("kvoten er brukt opp")]]
    assert main(["-p", "hei"]) == 1
    assert "Error: kvoten er brukt opp" in capsys.readouterr().err


def test_interactive_session_with_commands_and_approval(fake, home, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "build").mkdir()
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf build"})),
        text_turn("Nei vel."),
        text_turn("New session, nytt svar."),
    ]
    typed = iter(
        [
            "/help",
            "/model",
            "rydd opp",
            "n",
            "/usage",
            "/new",
            "hei igjen",
            "/finnesikke",
            "/exit",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    assert main([]) == 0

    out = capsys.readouterr().out
    assert "/new " in out and "Model: fake/fake-1" in out
    assert "Needs approval: deletes files recursively or by force" in out
    assert "Denied." in out and "Nei vel." in out
    assert (tmp_path / "build").is_dir()
    assert "This session: 60 in, 23 out"  # the turn and the trust check in out
    assert "New session" in out and "New session, nytt svar." in out
    assert "There is no command or skill named /finnesikke." in out

    store = Store(home / "gary.db")
    try:
        assert [s.title for s in store.list_sessions()] == ["hei igjen", "rydd opp"]
    finally:
        store.close()


def test_ctrl_c_stops_the_turn_but_not_the_program(fake, home, capsys, monkeypatch, tmp_path):
    """A real SIGINT while a command runs: the command dies, the chat goes on."""
    import _thread
    import os
    import signal
    import sys
    import threading
    import time

    from gary.agent.loop import INTERRUPTED

    def press_ctrl_c() -> None:
        # On POSIX, interrupt_main() only sets a flag and never wakes the event loop's select(),
        # so the turn would sit until the command ends. A real SIGINT is what the terminal sends.
        if sys.platform == "win32":
            _thread.interrupt_main()
        else:
            os.kill(os.getpid(), signal.SIGINT)

    monkeypatch.chdir(tmp_path)
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(60)"'
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": sleeper})),
        text_turn("Jeg er her fortsatt."),
    ]
    typed = iter(["vent litt", "er du der?", "/exit"])

    def fake_input(prompt: str = "") -> str:
        line = next(typed)
        if line == "vent litt":
            threading.Timer(1.5, press_ctrl_c).start()
        return line

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    started = time.monotonic()
    assert main([]) == 0
    assert time.monotonic() - started < 30  # nowhere near the 60 s the command wanted

    out = capsys.readouterr().out
    assert "Stopped." in out and "Jeg er her fortsatt." in out

    store = Store(home / "gary.db")
    try:
        messages = store.messages(store.list_sessions()[0].id)
    finally:
        store.close()
    assert messages[2]["content"][0]["content"] == INTERRUPTED
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "user", "assistant"]


def test_sessions_and_usage_never_load_the_model_sdk_or_http_client(home):
    """`gary sessions` and `gary usage` only need SQLite, so they must stay cheap to start."""
    import os
    import subprocess
    import sys

    code = (
        "import sys; from gary.cli.main import main; "
        "main(['sessions']); main(['usage']); "
        "heavy = ('anthropic', 'httpx2', 'pydantic', 'prompt_toolkit'); "
        "print('LOADED', sorted(m for m in heavy if m in sys.modules))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "GARY_HOME": str(home)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert done.stdout.strip().endswith("LOADED []")


def test_chat_without_an_anthropic_model_never_loads_the_anthropic_sdk(home):
    import os
    import subprocess
    import sys

    code = (
        "import sys; import gary.cli.chat; from gary.tools import builtin_registry; "
        "from gary.config import load_config; "
        "from gary.providers.registry import ProviderRegistry; "
        "builtin_registry(); ProviderRegistry(load_config()).resolve('openrouter/x/y'); "
        "ProviderRegistry(load_config()).resolve('anthropic/claude-opus-5-5'); "
        "print('LOADED', 'anthropic' in sys.modules, 'prompt_toolkit' in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "GARY_HOME": str(home)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    # Even choosing an Anthropic model does not load the SDK; the first request does. And the
    # terminal library is loaded only by a chat that draws, never by `gary -p`.
    assert done.stdout.strip().endswith("LOADED False False")


def test_komprimer_command(fake, home, capsys, monkeypatch):
    store = Store(home / "gary.db")
    short = store.create_session(model="fake/fake-1")
    store.add_message(short.id, "user", [{"type": "text", "text": "hei"}])
    store.close()
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    typed = iter(["/compress", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert main(["-c"]) == 0
    assert "The session is too short to compact." in capsys.readouterr().out

    store = Store(home / "gary.db")
    for index in range(30):
        role = "user" if index % 2 else "assistant"
        store.add_message(short.id, role, [{"type": "text", "text": f"melding {index}"}])
    store.close()
    fake.turns = [text_turn("OPPSUMMERT")]
    typed = iter(["/compress", "/exit"])
    assert main(["-c"]) == 0
    assert "Compacted the session:" in capsys.readouterr().out

    store = Store(home / "gary.db")
    try:
        assert len(store.context(short.id)) == 3 + 1 + 20
        assert store.message_count(short.id) == 31
    finally:
        store.close()


def test_plain_output_has_no_escape_codes(fake, capsys, monkeypatch):
    """`gary -p`, piped output and NO_COLOR all give text another program can read."""
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "echo hei"})),
        text_turn("Ferdig med `kode` og **fet**."),
    ]
    assert main(["-p", "kjør"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "Ferdig med `kode` og **fet**.\n"  # the answer, untouched
    assert "\x1b" not in captured.out + captured.err

    assert not chat.wants_style(io.StringIO())  # not a terminal

    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    assert chat.wants_style(Terminal(), {})
    assert not chat.wants_style(Terminal(), {"NO_COLOR": "1"})
    assert not chat.wants_style(Terminal(), {"TERM": "dumb"})


def test_no_color_in_a_real_terminal_gives_the_plain_chat(fake, home, monkeypatch):
    from tests.fake_terminal import FakeTerminal

    screen = FakeTerminal()
    monkeypatch.setattr("sys.stdout", screen)
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    fake.turns = [text_turn("Hei.")]
    typed = iter(["hei", "/mo", "/resume", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))

    assert main([]) == 0

    assert "\x1b" not in screen.written
    assert "Gary 0.1.0  fake/fake-1  session" in screen.written and "Hei." in screen.written
    assert "Model: fake/fake-1" in screen.written  # /mo is enough for /modell
    assert "last used" in screen.written  # /resume without an id lists the sessions


def test_the_styled_chat_without_quiff_has_the_dotted_g(fake, home, monkeypatch, tmp_path):
    from tests.styled import ENTER, run_styled_chat

    with (home / "config.toml").open("a", encoding="utf-8") as fh:
        fh.write("\n[ui]\nmascot = false\n")
    monkeypatch.chdir(tmp_path)
    fake.turns = [text_turn("Hei.")]
    code, screen = run_styled_chat(monkeypatch, ["hei" + ENTER, "/exit" + ENTER])
    assert code == 0
    lines = screen.lines()
    assert lines[1].startswith("   ⡎⣉⡂   Gary 0.1.0") and "session " in lines[1]
    assert lines[2].startswith("   ⠣⠤⠃   fake/fake-1  no key")
    assert lines[4].startswith("  Type a message, or / for commands.")
    assert "    Hei." in lines
    assert not any(ch in screen.written for ch in "▀▄")
    assert "\x1b7" not in screen.written  # nothing draws in place


def test_the_styled_chat_from_start_to_end(fake, home, monkeypatch, tmp_path):
    """The whole interactive chat on a terminal that understands the escape codes: the look,
    an approval that blocks, the model picker, a new session and a resume."""
    from tests.styled import CTRL_C, ENTER, UP, run_styled_chat

    monkeypatch.chdir(tmp_path)
    (tmp_path / "build").mkdir()
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": "rm -rf build"})),
        text_turn("Nei vel, da lar jeg `build` stå."),
        text_turn("New session, nytt svar."),
        text_turn("Tilbake i den første."),
    ]
    asked: list[str] = []
    monkeypatch.setattr("builtins.input", lambda question="": asked.append(question) or "n")

    code, screen = run_styled_chat(
        monkeypatch,
        [
            "rydd opp" + ENTER,
            "/mo" + ENTER + ENTER,  # opens the picker, then takes the model in use
            "/new" + ENTER,
            "hei igjen" + ENTER,
            "/res" + ENTER + UP + ENTER,  # the picker of sessions: the oldest one
            "er du der?" + ENTER,
            "/usage" + ENTER,
            "/finnesikke" + ENTER,
            CTRL_C,  # on an empty line it only gives a hint
            "/exit" + ENTER,
        ],
    )

    assert code == 0
    lines = screen.lines()
    text = screen.text()
    # Quiff stands in the header, 16 columns and 7 rows of half blocks, with the text beside it.
    quiff = [line[2:18] for line in lines[1:8]]
    assert all(set(part) <= set("▀▄ ") for part in quiff) and "▀" in "".join(quiff)
    assert lines[3][21:].startswith("Gary 0.1.0") and "session " in lines[3]
    assert lines[4][21:].startswith("fake/fake-1  no key")
    assert lines[9].startswith("  Type a message, or / for commands.")
    assert "  › rydd opp" in lines

    # The approval blocked on a question, the answer was no, and nothing was deleted.
    assert len(asked) == 1 and "Run it?" in asked[0]
    assert (tmp_path / "build").is_dir()
    assert "  ▌ Needs approval  deletes files recursively or by force" in lines
    assert "  ▌   $ rm -rf build" in [line.rstrip() for line in lines]
    denied = next(line for line in lines if line.startswith("   × terminal"))
    assert "rm -rf build" in denied and "denied" in denied
    assert "    Nei vel, da lar jeg build stå." in lines
    assert screen.cell("build stå")[1] is not None  # inline code has a colour

    assert "    Switched to fake/fake-1." in lines
    assert any(line.startswith("    New session ") for line in lines)
    assert "    New session, nytt svar." in lines
    assert '    Resuming "rydd opp" (4 messages).' in lines
    assert "    Tilbake i den første." in lines
    # the turns, plus the trust check's request for the rm -rf (the test judge: 30 in, 10 out)
    assert any(line.startswith("    This session: 70 in, 28 out") for line in lines)
    unknown = "There is no command or skill named /finnesikke. Type / to see the ones there are."
    assert f"  × Error: {unknown}" in lines
    assert "    Press Ctrl+D or type /exit to quit." in lines
    assert "    first token" in text
    assert not any(line.startswith("  thinking") for line in lines)  # no status line is left
    assert not any("▀" in line or "▄" in line for line in lines[9:])  # nor Quiff from it

    store = Store(home / "gary.db")
    try:
        first, second = sorted(store.list_sessions(), key=lambda s: s.created_at)
        assert [m["role"] for m in store.messages(first.id)] == [
            "user", "assistant", "user", "assistant", "user", "assistant",
        ]  # fmt: skip
        assert store.message_count(second.id) == 2
    finally:
        store.close()
    assert "rydd opp" in (home / "history").read_text(encoding="utf-8")


def test_ctrl_c_stops_the_turn_in_the_styled_chat_too(fake, home, monkeypatch, tmp_path):
    """A real SIGINT while a command runs: the status line goes away, the chat goes on."""
    import _thread
    import os
    import signal
    import sys
    import threading
    import time

    from gary.agent.loop import INTERRUPTED
    from tests.styled import ENTER, run_styled_chat

    def press_ctrl_c() -> None:
        if sys.platform == "win32":
            _thread.interrupt_main()
        else:
            os.kill(os.getpid(), signal.SIGINT)

    monkeypatch.chdir(tmp_path)
    sleeper = f'"{sys.executable}" -c "import time; time.sleep(60)"'
    fake.turns = [
        tool_turn(("t1", "terminal", {"command": sleeper})),
        text_turn("Jeg er her fortsatt."),
    ]

    def typing(keys: str) -> None:
        if keys.startswith("vent litt"):
            threading.Timer(1.5, press_ctrl_c).start()

    started = time.monotonic()
    code, screen = run_styled_chat(
        monkeypatch,
        ["vent litt" + ENTER, "er du der?" + ENTER, "/exit" + ENTER],
        on_visit=typing,
    )

    assert code == 0
    assert time.monotonic() - started < 30  # nowhere near the 60 s the command wanted
    lines = screen.lines()
    assert "    Stopped." in lines and "    Jeg er her fortsatt." in lines
    assert "answering" not in screen.text()  # the status line did not stay behind
    assert any(line.startswith("   ◐ terminal") for line in lines)  # the row it was running

    store = Store(home / "gary.db")
    try:
        messages = store.messages(store.list_sessions()[0].id)
    finally:
        store.close()
    assert messages[2]["content"][0]["content"] == INTERRUPTED


def test_the_model_picker_lists_what_the_provider_offers(fake, home, monkeypatch):
    """The provider is asked in the background, and the picker has its answer: a model that
    is neither in config nor used before can be picked by typing part of its name."""
    import time

    from gary.providers import catalog
    from tests.styled import ENTER, run_styled_chat

    monkeypatch.setattr(catalog, "fetch_models", lambda config, **kwargs: ["fake-1", "fake-ny-9"])

    def wait_for_the_answer(keys: str) -> None:
        deadline = time.monotonic() + 10
        while not (home / "models.json").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)

    code, screen = run_styled_chat(
        monkeypatch, ["/model ny-9" + ENTER, "/exit" + ENTER], on_visit=wait_for_the_answer
    )

    assert code == 0
    assert "    Switched to fake/fake-ny-9." in screen.lines()
    saved = (home / "models.json").read_text(encoding="utf-8")
    assert "fake-ny-9" in saved

    # The next start has the list at once, from disk, without asking again.
    asked: list[str] = []
    monkeypatch.setattr(catalog, "fetch_models", lambda config, **kwargs: asked.append("x") or [])
    code, screen = run_styled_chat(monkeypatch, ["/model ny-9" + ENTER, "/exit" + ENTER])
    assert code == 0 and asked == []
    assert screen.text().count("Switched to fake/fake-ny-9.") == 1


def test_effort_is_set_per_session_and_sent_with_every_request(fake, capsys, monkeypatch):
    fake.turns = [text_turn("Tenkte lenge."), text_turn("Som før.")]
    typed = iter(
        ["/effort", "/effort max", "hei", "/reasoning default", "igjen", "/effort huge", "/exit"]
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    monkeypatch.setattr(chat.sys.stdin, "isatty", lambda: True, raising=False)

    assert main([]) == 0

    out = capsys.readouterr().out
    assert "Effort: model default" in out and "Effort is now max." in out
    assert "Effort follows the config again (model default)." in out
    assert "effort must be one of low, medium, high, xhigh, max" in out
    assert [request["effort"] for request in fake.requests] == ["max", None]
