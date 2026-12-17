"""A turn that goes in circles is noticed and stopped (gary/agent/progress.py, issue 2), and
work that only looks repetitive is left alone."""

from __future__ import annotations

import copy
import dataclasses
import io
import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from gary.agent.events import SubagentFinished, TextDelta, TurnDone, TurnError
from gary.agent.loop import NO_PROGRESS, Agent, fold_notes
from gary.agent.progress import NEUTRAL, NEW, NUDGE, REPEAT, STOP, ProgressWatch, normalize
from gary.config import ConfigError, ProgressConfig, parse_config
from gary.processes import ProcessRegistry
from gary.providers.base import Completed, Usage
from gary.strings import t
from gary.tools import builtin_registry
from gary.tools.base import Tool, ToolContext, ToolResult
from tests.conftest import (
    FAKE_MODEL,
    FakeProvider,
    FakeRegistry,
    collect,
    make_agent,
    text_turn,
    tool_turn,
)

NUDGE_MARK = "[Gary: no progress]"
STOP_MARK = "[Gary: stopped]"
REPORT = "The web service fails at start: port 8080 is already in use. Not fixed yet."


# what the model got ----------------------------------------------------------------------------


def _texts(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    out: list[str] = []
    for block in content or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            out.append(str(block.get("text") or ""))
        elif block.get("type") == "tool_result":
            out += _texts(block.get("content"))
    return out


def told(request: dict[str, Any], mark: str) -> bool:
    """Whether the last message of a request carries ``mark`` (as the model reads it)."""
    last = fold_notes(request["messages"])[-1]
    return last["role"] == "user" and any(mark in text for text in _texts(last["content"]))


def assert_valid_history(messages: list[dict[str, Any]]) -> None:
    """What a provider accepts: roles alternate, and every tool call has its result next."""
    for before, after in itertools.pairwise(messages):
        assert before["role"] != after["role"], (before, after)
    for index, message in enumerate(messages):
        if message["role"] != "assistant":
            continue
        calls = {b["id"] for b in message["content"] if b.get("type") == "tool_use"}
        if not calls:
            continue
        answers = messages[index + 1]["content"]
        assert calls == {b["tool_use_id"] for b in answers if b.get("type") == "tool_result"}


# the loop from the issue ----------------------------------------------------------------------


def journal(n: int) -> str:
    """The same journal excerpt each time, apart from timestamps, PIDs and spacing."""
    second = 10 + n
    pid = 4100 + 7 * n
    gap = " " * (1 + n % 3)
    if n % 2:
        stamp = lambda s: f"2026-12-15T10:42:{s:02d}.{n:06d}+0000"  # noqa: E731
    else:
        stamp = lambda s: f"Dec 15 10:42:{s:02d}"  # noqa: E731
    lines = [
        f"{stamp(second)} box web[{pid}]:{gap}Starting web service...",
        f"{stamp(second)} box web[{pid}]: config: reading /etc/web/web.conf",
        f"{stamp(second + 1)} box web[{pid}]: error: listen tcp :8080: address already in use",
        f"{stamp(second + 1)} box systemd[1]: web.service: Main process exited, status=1/FAILURE",
        f"{stamp(second + 1)} box systemd[1]:{gap}web.service: Failed with result 'exit-code'.",
    ]
    return "\n".join(lines) + ("\n" if n % 3 else "  \n")


# The commands change a little each time, as they did in the issue: other flags, a pipe through
# head, tr or od, and now and then a hash of the excerpt compared with the last one.
SUFFIXES = [
    "",
    " | head -n 40",
    " | tr -s ' '",
    " | sed -n '1,40p'",
    " | md5sum | cut -c1-32 | diff -q - /tmp/last.md5 >/dev/null && echo SAME",
    " | cat",
    " | head -40",
    " | od -c | head -c 0; journalctl -u web --no-pager -n 40",
]


def journal_command(n: int) -> str:
    flags = ["-u web --no-pager -n 40", "--no-pager -u web -n40", "-u web.service -n 40 --no-pager"]
    return f"journalctl {flags[n % 3]}{SUFFIXES[n % len(SUFFIXES)]}"


class FakeTerminal:
    """A terminal whose output is the journal for every journalctl command."""

    def __init__(self, outputs: Callable[[str, int], tuple[str, bool]] | None = None) -> None:
        self.calls: list[str] = []
        self.outputs = outputs or self._journal
        self.tool = Tool(
            name="terminal",
            description="test terminal",
            input_schema={
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
            run=self._run,
            summarize=lambda args: str(args.get("command", "")),
        )

    @staticmethod
    def _journal(command: str, n: int) -> tuple[str, bool]:
        if "echo SAME" in command:
            return "SAME", False
        return journal(n), False

    async def _run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.calls.append(args["command"])
        output, error = self.outputs(args["command"], len(self.calls))
        return ToolResult(output, error)


class ScriptedModel(FakeProvider):
    """A model whose next answer depends on what it was sent: ``answer(request, n)`` gives the
    items of answer ``n``."""

    def __init__(self, answer: Callable[[dict[str, Any], int], list[Any]]) -> None:
        super().__init__()
        self.answer = answer

    async def stream(self, **request: Any):
        self.requests.append(copy.deepcopy(request))
        for item in self.answer(request, len(self.requests)):
            yield item


def call(n: int, name: str, args: dict[str, Any], text: str = "") -> list[Any]:
    content: list[dict[str, Any]] = [
        {"type": "tool_use", "id": f"c{n}", "name": name, "input": args}
    ]
    if text:
        content.insert(0, {"type": "text", "text": text})
    return [Completed(content, "tool_use", Usage(20, 8), "fake-1")]


def looping_model() -> ScriptedModel:
    """The model from the issue: it reads the journal again and again, also after it was told,
    and writes what it found only when the turn is ended."""

    def answer(request: dict[str, Any], n: int) -> list[Any]:
        if told(request, STOP_MARK):
            return text_turn(REPORT)
        return call(n, "terminal", {"command": journal_command(n)}, "Checking the log again.")

    return ScriptedModel(answer)


def test_the_journal_excerpts_are_the_same_once_normalized():
    assert len({normalize(journal(n)) for n in range(1, 30)}) == 1
    assert normalize(journal(1)) != normalize(journal(1).replace("8080", "8081"))


async def test_the_loop_from_the_issue_is_told_and_then_stopped_well_before_the_step_limit(
    config, store
):
    terminal = FakeTerminal()
    model = looping_model()
    agent = make_agent(config, store, model, [terminal.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "Change the web service to listen on 8081.")

    # the model was told, in the conversation, and went on anyway
    nudged = [i for i, r in enumerate(model.requests) if told(r, NUDGE_MARK)]
    assert nudged, "the model was never told"
    note = next(
        text
        for text in _texts(fold_notes(model.requests[nudged[0]]["messages"])[-1]["content"])
        if NUDGE_MARK in text
    )
    assert "nothing you had not already seen" in note and "tell the user what you found" in note
    assert len(terminal.calls) > nudged[0] + 1  # it carried on after the note
    # then the turn ended on its own, far below the step limit, and asked for what it found
    assert told(model.requests[-1], STOP_MARK)
    assert isinstance(events[-1], TurnError)
    assert events[-1].message == t("error.no_progress")
    assert len(model.requests) <= 15 < config.max_steps
    assert len(terminal.calls) == len(model.requests) - 1  # nothing ran after the stop
    assert any(isinstance(e, TextDelta) and REPORT in e.text for e in events)

    # the history keeps what it found and why it stopped; the notes are marked for the clients
    stored = store.messages(session.id)
    last = stored[-1]
    assert last["role"] == "assistant"
    assert _texts(last["content"]) == [REPORT, t("error.no_progress")]
    notes = [m for m in stored if (m.get("meta") or {}).get("auto") == NO_PROGRESS]
    assert len(notes) == 2  # the note, and the stop
    assert all(b.get("type") == "tool_result" for m in notes for b in m["content"][:1])
    assert_valid_history([{"role": m["role"], "content": m["content"]} for m in stored])


async def test_continue_after_the_stop_goes_on_from_a_valid_history(config, store):
    terminal = FakeTerminal()
    agent = make_agent(config, store, looping_model(), [terminal.tool])
    session = store.create_session(model=FAKE_MODEL)
    await collect(agent, session.id, "Change the web service to listen on 8081.")

    after = FakeProvider([text_turn("Port 8080 belongs to an old process; I stopped there.")])
    agent.providers = FakeRegistry(after)  # type: ignore[assignment]
    events = await collect(agent, session.id, "continue")

    assert isinstance(events[-1], TurnDone)
    sent = after.requests[0]["messages"]
    assert_valid_history(sent)
    assert sent[-1]["content"][0]["text"] == "continue"
    # every turn gets a fresh watch: this one was not told anything
    assert not told(after.requests[0], NUDGE_MARK)


async def test_a_model_that_still_calls_tools_when_stopped_runs_nothing_more(config, store):
    terminal = FakeTerminal()
    model = ScriptedModel(lambda r, n: call(n, "terminal", {"command": journal_command(n)}))
    agent = make_agent(config, store, model, [terminal.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "fix it")

    assert isinstance(events[-1], TurnError) and events[-1].message == t("error.no_progress")
    assert len(terminal.calls) == len(model.requests) - 1
    last = store.messages(session.id)[-1]
    assert last["content"] == [{"type": "text", "text": t("error.no_progress")}]
    assert_valid_history(
        [{"role": m["role"], "content": m["content"]} for m in store.messages(session.id)]
    )


async def test_a_model_that_changes_course_after_the_note_is_not_stopped(config, store, tmp_path):
    terminal = FakeTerminal(
        lambda command, n: (
            (f"listening on :{8000 + n}", False)
            if command.startswith("ss ")
            else FakeTerminal._journal(command, n)
        )
    )

    def answer(request: dict[str, Any], n: int) -> list[Any]:
        if any(told(r, NUDGE_MARK) for r in model.requests):
            if n < 12:
                return call(n, "terminal", {"command": f"ss -ltnp sport = :{8000 + n}"})
            return text_turn("Port 8080 is taken by an old process.")
        return call(n, "terminal", {"command": journal_command(n)})

    model = ScriptedModel(answer)
    agent = make_agent(config, store, model, [terminal.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "why does it fail?")

    assert isinstance(events[-1], TurnDone)
    assert sum(told(r, NUDGE_MARK) for r in model.requests) == 1


async def test_it_can_be_switched_off(config, store):
    config = dataclasses.replace(config, max_steps=20, progress=ProgressConfig(enabled=False))
    terminal = FakeTerminal()
    model = looping_model()
    agent = make_agent(config, store, model, [terminal.tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "fix it")

    assert not any(told(r, NUDGE_MARK) for r in model.requests)
    assert isinstance(events[-1], TurnError) and "20 steps" in events[-1].message


async def test_stop_after_zero_only_tells_the_model(config, store):
    config = dataclasses.replace(config, max_steps=20, progress=ProgressConfig(stop_after=0))
    model = looping_model()
    agent = make_agent(config, store, model, [FakeTerminal().tool])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "fix it")

    assert any(told(r, NUDGE_MARK) for r in model.requests)
    assert not any(told(r, STOP_MARK) for r in model.requests)
    assert isinstance(events[-1], TurnError) and "20 steps" in events[-1].message


# the rule itself --------------------------------------------------------------------------------


def test_a_and_b_in_turn_is_caught_too():
    watch = ProgressWatch(3, 8)
    kinds = [
        watch.observe("terminal", {"command": f"cmd {i}"}, "A" * 100 if i % 2 else "B" * 100)
        for i in range(8)
    ]
    assert kinds[:2] == [NEW, NEW] and set(kinds[2:]) == {REPEAT}
    assert watch.verdict() == NUDGE


def test_a_burst_of_repeats_in_one_step_costs_a_note_not_the_turn():
    watch = ProgressWatch(3, 8)
    for i in range(12):  # twelve repeats in one step: told, not stopped
        watch.observe("terminal", {"command": f"cat log{i}"}, "x" * 200)
    assert watch.verdict() == NUDGE
    # the model reacts: something new, then a few looks back
    watch.observe("terminal", {"command": "ss -ltn"}, "LISTEN 0 4096 *:8080 " * 10)
    assert watch.verdict() == ""
    for _ in range(3):
        watch.observe("terminal", {"command": "cat log"}, "x" * 200)
        assert watch.verdict() == ""
    # five net repeats after the note: now it ends
    for _ in range(3):
        watch.observe("terminal", {"command": "cat log"}, "x" * 200)
    assert watch.verdict() == STOP


def test_after_compaction_reading_again_is_not_a_repeat():
    watch = ProgressWatch(3, 8)
    for _ in range(4):
        watch.observe("read_file", {"path": "big.py"}, "def f(): pass\n" * 100)
    assert watch.verdict() == NUDGE
    watch.forget()
    assert watch.observe("read_file", {"path": "big.py"}, "def f(): pass\n" * 100) == NEW
    assert watch.score == 0 and watch.verdict() == ""


def test_news_pays_off_repeats():
    watch = ProgressWatch(3, 8)
    for i in range(30):  # a repeat after each new finding: never a pattern worth a word
        watch.observe("terminal", {"command": f"step {i}"}, f"result {i} " * 20)
        watch.observe("terminal", {"command": f"again {i}"}, f"result {i} " * 20)
        assert watch.verdict() == ""


def test_what_never_counts():
    watch = ProgressWatch(3, 8)
    for _ in range(10):
        assert watch.observe("todo", {"todos": []}, "Updated") == NEUTRAL
    out = "p1  running for 3 s  `make` (still running after 30 s)\n\n[no new output]"
    assert watch.observe("process", {"action": "wait", "id": "p1"}, out) == NEW
    for _ in range(10):
        assert watch.observe("process", {"action": "wait", "id": "p1"}, out) == NEUTRAL
    for i in range(10):  # the same short answer to other commands, or other paths
        assert watch.observe("terminal", {"command": f"mkdir d{i}"}, "[no output]") in (
            NEW,
            NEUTRAL,
        )
        assert watch.observe("read_file", {"path": f"p{i}/x.py"}, "1\tpass\n" * 50) in (
            NEW,
            NEUTRAL,
        )
    assert watch.score == 0


@pytest.mark.parametrize(
    ("command", "poll"),
    [
        ("sleep 30; tail -n 3 build.log", True),
        ("sleep 0.5 && gh run view 42", True),
        ("until curl -s :8080; do sleep 2; done", True),
        ("sleep 0; cat log", False),
        ("cat sleep.log", False),
        ("tail -n 3 build.log", False),
    ],
)
def test_a_command_that_sleeps_first_is_a_poll(command, poll):
    from gary.agent.progress import is_poll

    assert is_poll("terminal", {"command": command}) is poll


def test_normalize_keeps_what_matters():
    assert normalize("3 passed in 0.12s") == normalize("3 passed in 0.31s")
    assert normalize("3 passed in 0.12s") != normalize("2 passed, 1 failed in 0.12s")
    assert normalize("2026-12-15 10:00:01 INFO up") != normalize("2026-12-15 10:00:01 WARN up")
    assert normalize("pid 123 at 0x7ffe12") == normalize("pid 9   at 0x1")
    assert normalize("\x1b[31mred\x1b[0m") == "red"
    assert normalize("[1] a") != normalize("[2] a")


# settings ---------------------------------------------------------------------------------------


def test_the_settings_and_their_defaults(home):
    assert parse_config(home, "").progress == ProgressConfig(True, 3, 8)
    loaded = parse_config(home, "[progress]\nnudge_after = 4\nstop_after = 0\n").progress
    assert loaded == ProgressConfig(True, 4, 0)
    assert not parse_config(home, "[progress]\nenabled = false\n").progress.enabled
    for bad in ("stop_after = 3", "nudge_after = 0", "stop_after = -1", "enabled = 1", "x = 1"):
        with pytest.raises(ConfigError, match=r"\[progress\]"):
            parse_config(home, f"[progress]\n{bad}\n")


# work that is not a loop --------------------------------------------------------------------------


async def _quiet_turn(config, store, answers: list[list[Any]], tools: list[Tool], cwd=None):
    """Run ``answers`` (then a final answer) and check nobody was told anything."""
    provider = FakeProvider([*answers, text_turn("Done.")])
    agent = make_agent(config, store, provider, tools)
    session = store.create_session(model=FAKE_MODEL, cwd=str(cwd) if cwd else "")
    events = await collect(agent, session.id, "go")
    assert isinstance(events[-1], TurnDone), events[-1]
    assert not any(told(r, NUDGE_MARK) or told(r, STOP_MARK) for r in provider.requests)
    return provider, session


async def test_waiting_on_a_real_background_process_is_not_a_loop(config, store, tmp_path):
    registry = builtin_registry()
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(
            provider := FakeProvider(
                [
                    tool_turn(
                        (
                            "b",
                            "terminal",
                            {"command": "sleep 7; echo built", "background": True},
                        )
                    ),
                    *[
                        tool_turn(
                            (f"w{i}", "process", {"action": "wait", "id": "p1", "timeout": 1})
                        )
                        for i in range(6)
                    ],
                    tool_turn(("r", "process", {"action": "read", "id": "p1"})),
                    text_turn("Built."),
                ]
            )
        ),  # type: ignore[arg-type]
        tools=registry,
        policy=__import__("gary.agent.approval", fromlist=["ApprovalPolicy"]).ApprovalPolicy(),
    )
    agent.processes = ProcessRegistry()
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    try:
        events = await collect(agent, session.id, "build it")
    finally:
        await agent.processes.kill_session(session.id)
    assert isinstance(events[-1], TurnDone)
    waits = [_texts(r["messages"][-1]["content"]) for r in provider.requests[2:7]]
    assert sum("still running" in " ".join(w) for w in waits) >= 3  # it really waited
    assert not any(told(r, NUDGE_MARK) for r in provider.requests)


async def test_a_build_polled_with_a_sleep_is_not_a_loop(config, store):
    def build(command: str, n: int) -> tuple[str, bool]:
        if n < 14:
            return "[ 42%] Building CXX object src/CMakeFiles/app.dir/engine.cpp.o\n" * 3, False
        return "[100%] Built target app", False

    terminal = FakeTerminal(build)
    answers = [
        tool_turn((f"c{i}", "terminal", {"command": "sleep 20; tail -n 3 build.log"}))
        for i in range(14)
    ]
    await _quiet_turn(config, store, answers, [terminal.tool])


async def test_a_status_check_whose_answer_changes_is_not_a_loop(config, store):
    terminal = FakeTerminal(lambda c, n: (f"deploy 42: {n * 10}% of the hosts updated", False))
    answers = [
        tool_turn((f"c{i}", "terminal", {"command": "gary-deploy status 42"})) for i in range(10)
    ]
    await _quiet_turn(config, store, answers, [terminal.tool])


async def test_reading_different_files_that_are_short_or_alike_is_not_a_loop(
    config, store, tmp_path
):
    same_config = "".join(f"option_{i} = {i}\n" for i in range(40))
    for i in range(8):
        (tmp_path / f"pkg{i}").mkdir()
        (tmp_path / f"pkg{i}" / "__init__.py").write_text('"""A package."""\n')
        (tmp_path / f"pkg{i}" / "settings.toml").write_text(same_config)
    answers = []
    for i in range(8):
        answers.append(tool_turn((f"r{i}", "read_file", {"path": f"pkg{i}/__init__.py"})))
        answers.append(tool_turn((f"s{i}", "read_file", {"path": f"pkg{i}/settings.toml"})))
        answers.append(tool_turn((f"c{i}", "terminal", {"command": f"cat pkg{i}/__init__.py"})))
    tools = [t for t in builtin_registry().tools() if t.name in ("read_file", "terminal")]
    await _quiet_turn(config, store, answers, tools, cwd=tmp_path)


async def test_a_tool_that_fails_the_same_way_twice_and_is_then_fixed_is_not_a_loop(config, store):
    failed = (
        "F.\n=== FAILURES ===\n___ test_add ___\n    assert add(1, 2) == 3\nE   assert 4 == 3\n"
        "FAILED tests/test_add.py::test_add - assert 4 == 3\n1 failed, 1 passed in {t}s\n\n"
        "[exit code 1]"
    )

    def run(command: str, n: int) -> tuple[str, bool]:
        if command.startswith("pytest"):
            return (failed.format(t=f"0.0{n}"), True) if n < 5 else ("2 passed in 0.02s", False)
        return "[no output]", False

    terminal = FakeTerminal(run)
    answers = [
        tool_turn(("t1", "terminal", {"command": "pytest -q"})),
        tool_turn(("e1", "terminal", {"command": "sed -i 's/a - b/a + b/' calc.py"})),
        tool_turn(("t2", "terminal", {"command": "pytest -q"})),
        tool_turn(("e2", "terminal", {"command": "sed -i 's/a \\* b/a + b/' calc.py"})),
        tool_turn(("t3", "terminal", {"command": "pytest -q"})),
    ]
    await _quiet_turn(config, store, answers, [terminal.tool])


# subagents ---------------------------------------------------------------------------------------


class RoutingModel(FakeProvider):
    """The parent and each child answered by their own function, chosen by a word in the first
    message of the conversation."""

    def __init__(self, routes: dict[str, Callable[[dict[str, Any], int], list[Any]]]) -> None:
        super().__init__()
        self.routes = routes
        self.counts: dict[str, int] = {}

    async def stream(self, **request: Any):
        self.requests.append(copy.deepcopy(request))
        first = " ".join(_texts(request["messages"][0]["content"]))
        key = next(k for k in self.routes if k in first)
        self.counts[key] = self.counts.get(key, 0) + 1
        for item in self.routes[key](request, self.counts[key]):
            yield item


async def test_a_subagent_that_goes_in_circles_is_stopped_and_its_parent_gets_what_it_found(
    config, store, tmp_path
):
    terminal = FakeTerminal()
    ran: list[str] = []

    def parent(request: dict[str, Any], n: int) -> list[Any]:
        if n == 1:
            tasks = [
                {"goal": "LOOPER: find why web fails", "name": "looper"},
                {"goal": "WORKER: count the config options", "name": "worker"},
            ]
            return tool_turn(("d1", "delegate", {"tasks": tasks}))
        ran.append(" ".join(_texts(request["messages"][-1]["content"])))
        return text_turn("Both reported.")

    def looper(request: dict[str, Any], n: int) -> list[Any]:
        if told(request, STOP_MARK):
            return text_turn(REPORT)
        return call(100 + n, "terminal", {"command": journal_command(n)})

    def worker(request: dict[str, Any], n: int) -> list[Any]:
        if n <= 6:
            return call(200 + n, "terminal", {"command": f"grep -c option_{n} settings.toml"})
        return text_turn("There are 6 options.")

    model = RoutingModel({"LOOPER": looper, "WORKER": worker, "PARENT": parent})
    tools = builtin_registry()
    tools._tools["terminal"] = terminal.tool  # the fake journal in the children
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(model),  # type: ignore[arg-type]
        tools=tools,
        policy=__import__("gary.agent.approval", fromlist=["ApprovalPolicy"]).ApprovalPolicy(),
    )
    agent.processes = ProcessRegistry()
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))

    events = await collect(agent, session.id, "PARENT: look into the web service")

    assert isinstance(events[-1], TurnDone)
    finished = {e.child_id: e for e in events if isinstance(e, SubagentFinished)}
    children = {c.title.split()[-1]: c for c in store.children(session.id)}
    looped = finished[children["looper"].id]
    assert looped.state == "failed" and looped.error == t("error.no_progress")
    assert looped.steps <= 15 < config.delegate.max_steps
    assert finished[children["worker"].id].state == "done"
    report = ran[0]
    assert REPORT in report and "There are 6 options." in report
    assert report.count(t("error.no_progress")) == 1  # once, as the error, not twice


# the clients -------------------------------------------------------------------------------------


async def test_the_terminal_says_why_the_turn_stopped_and_shows_what_was_found(config, store):
    from gary.cli.chat import Console, render_turn

    agent = make_agent(config, store, looping_model(), [FakeTerminal().tool])
    session = store.create_session(model=FAKE_MODEL)

    class Local:
        def run_turn(self, session_id: str, text: str, cwd: Path):
            return agent.run_turn(session_id, text, cwd=cwd)

    out = io.StringIO()
    ok = await render_turn(
        Local(), session.id, "fix it", Console(out, out, color=False), interactive=False
    )  # type: ignore[arg-type]
    text = out.getvalue()
    assert not ok
    assert REPORT in text
    assert f"Error: {t('error.no_progress')}" in text


# the daemon, with the real terminal -------------------------------------------------------------


def real_journal_command(n: int) -> str:
    """A real command whose output is the same journal each time but for its times and PID."""
    lines = (
        "for i in 1 2 3 4; do echo \"$(date '+%b %d %H:%M:%S.%N') box web[$$]:  "
        'error: listen tcp :8080: address already in use (attempt $i)"; done'
    )
    return lines + SUFFIXES[n % 4]


@pytest.fixture
def daemon_model(home, monkeypatch):
    from gary.providers import registry
    from tests.test_serve import CONFIG

    home.mkdir(parents=True)
    (home / "config.toml").write_text(CONFIG, encoding="utf-8")

    def answer(request: dict[str, Any], n: int) -> list[Any]:
        if _texts(request["messages"][-1]["content"]) == ["continue"]:
            assert_valid_history(request["messages"])
            return text_turn("An old web process holds port 8080; stop it first.")
        if told(request, STOP_MARK):
            return text_turn(REPORT)
        return call(n, "terminal", {"command": real_journal_command(n)}, "Reading the log.")

    model = ScriptedModel(answer)
    monkeypatch.setitem(registry.PROVIDER_TYPES, "fake", lambda config: model)
    return model


def test_the_daemon_sends_the_stop_and_keeps_it_for_every_app(home, daemon_model):
    import httpx2

    from gary.server.info import TOKEN_FILE
    from tests.test_serve import Daemon, new_session, run_turn

    running = Daemon().start()
    try:
        token = (home / TOKEN_FILE).read_text(encoding="ascii").strip()
        with httpx2.Client(
            base_url=f"http://127.0.0.1:{running.port}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        ) as api:
            session_id = new_session(api)
            stream = run_turn(api, session_id, "Make the web service listen on 8081.")
            stored = api.get(f"/v1/sessions/{session_id}", params={"messages": 1}).json()
            again = run_turn(api, session_id, "continue")
    finally:
        running.close()

    # live: the report streams, then the same turn_error every app already shows
    types = [e["type"] for e in stream]
    assert types[-2:] == ["turn_error", "stream_end"]
    assert stream[-2]["message"] == t("error.no_progress")
    assert REPORT in "".join(e.get("text", "") for e in stream if e["type"] == "text_delta")
    assert types.count("tool_started") == types.count("tool_finished") <= 14
    # reopened: the report and the notice are the last answer; the notes are marked
    messages = stored["messages"]
    assert _texts(messages[-1]["content"]) == [REPORT, t("error.no_progress")]
    marked = [m for m in messages if (m.get("meta") or {}).get("auto") == NO_PROGRESS]
    assert [any(NUDGE_MARK in x for x in _texts(m["content"])) for m in marked] == [True, False]
    assert any(STOP_MARK in x for x in _texts(marked[-1]["content"]))
    # "continue" goes on from the stored history
    assert [e["type"] for e in again][-2:] == ["turn_done", "stream_end"]


# Gary's computer: found by replaying the watch over a real history, where the only notes and
# stops it would have given were in long browser sessions ---------------------------------------


def _shot(size: int) -> list[dict[str, Any]]:
    return [{"type": "attachment", "id": f"id{size}", "media_type": "image/jpeg", "size": size}]


def test_screenshots_of_a_page_that_changes_are_not_repeats():
    watch = ProgressWatch(3, 8)
    kinds = [
        watch.observe(
            "computer",
            {"action": "screenshot"},
            "Screenshot of https://shop.example/.",
            False,
            _shot(40_000 + i),
        )
        for i in range(20)
    ]
    assert kinds == [NEW] * 20
    assert watch.verdict() == ""


def test_the_same_screenshot_again_and_again_is_a_repeat():
    watch = ProgressWatch(3, 8)
    kinds = [
        watch.observe(
            "computer",
            {"action": "screenshot"},
            "Screenshot of https://shop.example/.",
            False,
            _shot(40_000),
        )
        for _ in range(4)
    ]
    assert kinds == [NEW, REPEAT, REPEAT, REPEAT]
    assert watch.verdict() == NUDGE


def test_acting_on_the_computer_is_never_a_repeat_and_its_wait_is_waiting():
    watch = ProgressWatch(3, 8)
    for _ in range(30):
        assert watch.observe("computer", {"action": "click", "ref": "12"}, "Clicked.") == NEUTRAL
        assert watch.observe("computer", {"action": "scroll", "dy": 500}, "Scrolled.") == NEUTRAL
        assert watch.observe("computer", {"action": "key", "key": "Tab"}, "Pressed.") == NEUTRAL
        assert watch.observe("computer", {"action": "wait", "seconds": 2}, "Waited.") in (
            NEW,
            NEUTRAL,
        )
        assert watch.verdict() == ""


def test_a_browser_job_that_clicks_looks_and_waits_is_left_alone():
    """Next, look, next, look: the receipts are the same every time, the pages are not."""
    watch = ProgressWatch(3, 8)
    for i in range(60):
        watch.observe("computer", {"action": "click", "ref": "next"}, "Clicked.")
        watch.observe("computer", {"action": "wait", "seconds": 1}, "Waited.")
        watch.observe(
            "computer",
            {"action": "screenshot"},
            "Screenshot of https://shop.example/.",
            False,
            _shot(30_000 + 17 * i),
        )
        assert watch.verdict() == ""


def test_clicking_at_a_page_that_never_changes_is_still_caught():
    watch = ProgressWatch(3, 8)
    page = "URL: https://shop.example/\nTitle: Shop\n\n" + "[1] Buy now " * 20
    verdicts = []
    for _ in range(12):
        watch.observe("computer", {"action": "click", "ref": "1"}, "Clicked.")
        watch.observe("computer", {"action": "page"}, page)
        verdicts.append(watch.verdict())
    assert NUDGE in verdicts and STOP in verdicts


def test_a_failed_step_on_the_computer_counts_like_any_failure():
    watch = ProgressWatch(3, 8)
    kinds = [
        watch.observe("computer", {"action": "click", "ref": "9"}, "No element 9.", True)
        for _ in range(3)
    ]
    assert kinds == [NEW, REPEAT, REPEAT]


# found in review: real work that reruns the same check after each step ----------------------


def test_editing_a_file_step_by_step_with_the_same_green_run_after_each_is_not_a_loop():
    watch = ProgressWatch(3, 8)
    green = "collected 40 items\n" + "." * 40 + "\n40 passed in 1.2s\n" + "x" * 200
    for step in range(20):
        assert (
            watch.observe("patch_file", {"path": "app.py", "old": f"a{step}"}, "Patched app.py.")
            == NEW
        )
        watch.observe("terminal", {"command": "pytest -q"}, green)
        assert watch.verdict() == ""


def test_a_failed_change_is_not_progress():
    watch = ProgressWatch(3, 8)
    out = "error: old text not found in app.py"
    kinds = [
        watch.observe("patch_file", {"path": "app.py", "old": "zz"}, out, True) for _ in range(3)
    ]
    assert kinds == [NEW, REPEAT, REPEAT]


def test_rereading_without_changing_anything_is_still_caught():
    watch = ProgressWatch(3, 8)
    log = "journal " * 50
    verdicts = []
    for i in range(12):
        watch.observe("terminal", {"command": f"journalctl -n {100 + i}"}, log)
        verdicts.append(watch.verdict())
    assert NUDGE in verdicts and STOP in verdicts


def test_an_older_gary_reads_the_compactions_table():
    """Rolling back to a Gary before migration 20 reads `compactions` with SELECT * into a fixed
    set of fields; a column added there broke every compacted chat after a rollback."""
    from gary.store import Store

    store = Store(":memory:")
    columns = {row[1] for row in store.conn.execute("PRAGMA table_info(compactions)")}
    assert columns == {
        "id",
        "session_id",
        "created_at",
        "head_last_id",
        "tail_first_id",
        "summary",
        "tokens_before",
        "tokens_after",
        "attempts",
        "reason",
    }
