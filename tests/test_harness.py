"""The harness's first round: retry and fallback, parallel tool calls, project instructions,
the task list, and memory tools on the session's agent's bank."""

from __future__ import annotations

import asyncio
import dataclasses
import time
from pathlib import Path
from typing import Any

import pytest

from gary.agent import loop as loop_module
from gary.agent import project
from gary.agent.approval import ApprovalPolicy
from gary.agent.compression import TASKS_HEADING, Compressor
from gary.agent.events import (
    ApprovalNeeded,
    ModelFallback,
    ProjectContext,
    Retrying,
    TodoUpdated,
    ToolFinished,
    ToolStarted,
    TurnDone,
    from_wire,
    to_wire,
)
from gary.agent.loop import Agent
from gary.config import CompressionConfig, ConfigError, parse_config
from gary.providers.base import ProviderError, retryable
from gary.providers.base import TextDelta as WireText
from gary.store import SUMMARY_PREFIX
from gary.tools.base import Tool, ToolContext, ToolRegistry, ToolResult
from gary.tools.todo import TODO
from tests.conftest import (
    FAKE_MODEL,
    FakeProvider,
    FakeRegistry,
    Recorder,
    collect,
    make_agent,
    text_turn,
    tool_turn,
)


@pytest.fixture(autouse=True)
def instant_retries(monkeypatch):
    """No real waiting between retries; the waits asked for are recorded instead."""
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(loop_module, "_wait", sleep)
    return waited


def kinds(events: list[Any]) -> list[str]:
    return [type(e).__name__ for e in events]


def overloaded(**extra: Any) -> ProviderError:
    return ProviderError("fake answered with error 529: Overloaded", status=529, **extra)


# retry and fallback ------------------------------------------------------------------------


async def test_a_request_that_fails_before_any_text_is_retried(config, store, instant_retries):
    provider = FakeProvider(
        [
            [overloaded()],
            [ProviderError("rate limited", status=429, retry_after=3.0)],
            [ProviderError("connection reset", transient=True)],
            text_turn("Back again."),
        ]
    )
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hi")

    retries = [e for e in events if isinstance(e, Retrying)]
    assert [(r.attempt, r.attempts) for r in retries] == [(1, 3), (2, 3), (3, 3)]
    assert retries[0].model == FAKE_MODEL and "529" in retries[0].reason
    # the backoff, the server's retry-after, the backoff
    assert instant_retries == [2.0, 3.0, 10.0]
    assert [r.seconds for r in retries] == instant_retries
    assert isinstance(events[-1], TurnDone) and len(provider.requests) == 4
    assert store.messages(session.id)[-1]["content"] == [{"type": "text", "text": "Back again."}]
    assert store.usage_for_session(session.id).requests == 1  # only the request that answered


async def test_giving_up_after_the_retries_ends_the_turn_with_the_error(config, store):
    provider = FakeProvider([[overloaded()] for _ in range(4)])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hi")

    assert kinds(events) == ["Retrying", "Retrying", "Retrying", "TurnError"]
    assert "Overloaded" in events[-1].message and len(provider.requests) == 4


@pytest.mark.parametrize(
    "error",
    [
        ProviderError("bad key", status=401),
        ProviderError("bad request", status=400),
        ProviderError("the plan is used up"),  # no status: nothing says it will pass
    ],
)
async def test_auth_errors_and_bad_requests_are_not_retried(config, store, error):
    provider = FakeProvider([[error]])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hi")

    assert kinds(events) == ["TurnError"] and len(provider.requests) == 1
    assert not retryable(error)


async def test_a_failure_after_text_keeps_the_text_and_is_not_retried(config, store):
    provider = FakeProvider([[WireText("Half an ans"), overloaded()]])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hi")

    assert kinds(events) == ["TextDelta", "TurnError"] and len(provider.requests) == 1
    assert store.messages(session.id)[-1] == {
        "role": "assistant",
        "content": [{"type": "text", "text": "Half an ans"}],
    }


async def test_a_long_retry_after_is_not_waited_for(config, store, instant_retries):
    """A used-up plan can ask for hours: the step goes straight to the fallback."""
    provider = FakeProvider([[ProviderError("limit", status=429, retry_after=3600.0)]])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "hi")

    assert kinds(events) == ["TurnError"] and instant_retries == []


class Registry:
    """Providers by name, so a fallback reaches another provider than the first."""

    def __init__(self, providers: dict[str, FakeProvider]) -> None:
        self.providers = providers

    def resolve(self, spec: str):
        name, _, model = spec.partition("/")
        if name not in self.providers:
            raise ConfigError(f"unknown provider '{name}'")
        return self.providers[name], model

    def media_support(self, spec: str) -> tuple[bool, bool]:
        self.resolve(spec)
        return True, True

    async def aclose(self) -> None:
        pass


def agent_with(config, store, providers: dict[str, FakeProvider], tools=None) -> Agent:
    return Agent(
        config=config,
        store=store,
        providers=Registry(providers),  # type: ignore[arg-type]
        tools=ToolRegistry(tools or []),
        policy=ApprovalPolicy(),
    )


async def test_after_the_retries_the_step_runs_on_the_next_fallback_model(home, store):
    config = parse_config(
        home,
        'model = "main/big"\nfallback = ["gone/model", "spare/small"]\n'
        '[providers.main]\ntype = "fake"\n[providers.spare]\ntype = "fake"\n',
    )
    main = FakeProvider([[overloaded()] for _ in range(4)])
    spare = FakeProvider(
        [
            tool_turn(("c1", "terminal", {"command": "ls"})),
            text_turn("Done on the spare."),
        ]
    )
    recorder = Recorder()
    agent = agent_with(config, store, {"main": main, "spare": spare}, [recorder.tool])
    session = store.create_session(model="main/big")

    events = await collect(agent, session.id, "do it")

    fallback = [e for e in events if isinstance(e, ModelFallback)]
    # "gone/model" has no provider and is skipped
    assert [(f.model, f.fallback) for f in fallback] == [("main/big", "spare/small")]
    assert spare.requests[0]["model"] == "small" and len(spare.requests) == 2  # whole turn
    assert len(main.requests) == 4 and isinstance(events[-1], TurnDone)
    assert store.models_used(session.id) == ["spare/small"]
    by_model = dict(store.usage_by_model_since(0))
    assert set(by_model) == {"spare/small"} and by_model["spare/small"].requests == 2
    # and the next turn starts on the session's own model again
    main.turns = [text_turn("Main is back.")]
    events = await collect(agent, session.id, "again")
    assert not any(isinstance(e, ModelFallback) for e in events) and len(main.requests) == 5


async def test_an_agent_has_its_own_fallback_list(home):
    config = parse_config(
        home,
        'model = "fake/a"\nfallback = ["fake/b"]\n[providers.fake]\ntype = "fake"\n'
        '[agents.merlin]\nfallback = ["fake/c", "fake/c"]\n[agents.seneca]\n',
    )
    assert config.fallback == ("fake/b",)
    assert config.agent("merlin").fallback == ("fake/c",)
    assert config.agent("seneca").fallback == ("fake/b",)  # the top-level list
    with pytest.raises(ConfigError, match="fallback"):
        parse_config(home, 'fallback = ["no-slash"]')


def test_settings_set_and_clear_the_fallback_list(home):
    from gary.configedit import ChangeError, ConfigEditor

    home.mkdir(parents=True)
    (home / "config.toml").write_text(
        'model = "fake/a"\n\n[providers.fake]\ntype = "fake"\n', encoding="utf-8"
    )
    editor = ConfigEditor(home)
    config, _ = editor.change({"fallback": ["fake/b", "fake/c", "fake/b"]})
    assert config.fallback == ("fake/b", "fake/c")
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert text.index("fallback") < text.index("[providers.fake]")  # a top-level key
    config, _ = editor.change({"fallback": []})
    assert config.fallback == () and "fallback" not in (home / "config.toml").read_text()
    with pytest.raises(ChangeError, match="provider/model"):
        editor.change({"fallback": "fake/b"})


def test_retry_events_go_over_the_wire_unchanged():
    for event in (
        Retrying(2.0, 1, 3, "claude/x", "overloaded"),
        ModelFallback("claude/x", "claude/y", "overloaded"),
        ProjectContext(["~/p/AGENTS.md"], "system"),
        TodoUpdated([{"content": "a", "status": "pending"}]),
    ):
        assert from_wire(to_wire(event)) == event


# parallel tool calls ------------------------------------------------------------------------


def slow_reader(name: str, delays: dict[str, float], log: list[str]) -> Tool:
    async def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        log.append(f"start {args['path']}")
        await asyncio.sleep(delays[args["path"]])
        log.append(f"end {args['path']}")
        return ToolResult(f"contents of {args['path']}")

    return Tool(
        name=name,
        description="reads",
        input_schema={
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        run=run,
        summarize=lambda args: str(args.get("path")),
        read_only=True,
    )


async def test_reads_run_at_the_same_time_and_results_go_back_in_call_order(config, store):
    log: list[str] = []
    reader = slow_reader("read_file", {"a": 0.3, "b": 0.05, "c": 0.15}, log)
    provider = FakeProvider(
        [
            tool_turn(
                ("1", "read_file", {"path": "a"}),
                ("2", "read_file", {"path": "b"}),
                ("3", "read_file", {"path": "c"}),
            ),
            text_turn("Read them."),
        ]
    )
    agent = make_agent(config, store, provider, [reader])
    session = store.create_session(model=FAKE_MODEL)

    started = time.monotonic()
    events = await collect(agent, session.id, "read three")
    elapsed = time.monotonic() - started

    assert elapsed < 0.45  # side by side, not 0.5 s one after another
    assert log[:3] == ["start a", "start b", "start c"]
    finished = [e.id for e in events if isinstance(e, ToolFinished)]
    assert finished == ["2", "3", "1"]  # in the order they ended
    assert [e.id for e in events if isinstance(e, ToolStarted)] == ["1", "2", "3"]
    results = provider.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["1", "2", "3"]  # in the order asked
    assert results[0]["content"] == "contents of a"


async def test_calls_that_change_things_run_one_by_one_in_order(config, store):
    """A write between two reads splits them: read, then write, then read, never reordered,
    and an approval is still asked on its own."""
    log: list[str] = []
    reader = slow_reader("read_file", {"a": 0.05, "b": 0.0}, log)

    async def write(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        log.append(f"write {args['command']}")
        return ToolResult("written")

    writer = Tool(
        name="terminal",
        description="runs",
        input_schema={"type": "object", "properties": {"command": {"type": "string"}}},
        run=write,
        summarize=lambda args: str(args.get("command")),
    )
    provider = FakeProvider(
        [
            tool_turn(
                ("1", "read_file", {"path": "a"}),
                ("2", "terminal", {"command": "rm -rf build"}),
                ("3", "read_file", {"path": "b"}),
            ),
            text_turn("Ok."),
        ]
    )
    agent = make_agent(config, store, provider, [reader, writer])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "go", approve=True)

    assert log == ["start a", "end a", "write rm -rf build", "start b", "end b"]
    assert sum(isinstance(e, ApprovalNeeded) for e in events) == 1
    results = provider.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["1", "2", "3"]


async def test_an_interrupt_during_parallel_reads_answers_every_call(config, store):
    log: list[str] = []
    reader = slow_reader("read_file", {"a": 5.0, "b": 0.0}, log)
    provider = FakeProvider(
        [
            tool_turn(("1", "read_file", {"path": "a"}), ("2", "read_file", {"path": "b"})),
        ]
    )
    agent = make_agent(config, store, provider, [reader])
    session = store.create_session(model=FAKE_MODEL)

    async def run() -> None:
        async for _ in agent.run_turn(session.id, "go"):
            pass

    task = asyncio.create_task(run())
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    results = store.messages(session.id)[-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["1", "2"]
    assert results[0]["is_error"] and "Interrupted" in results[0]["content"]
    assert results[1]["content"] == "contents of b"


def test_mcp_calls_read_only_by_their_annotation():
    from gary.config import McpServerConfig
    from gary.mcp.manager import McpManager

    manager = McpManager({"s": McpServerConfig(name="s", url="http://127.0.0.1:1")})
    manager.tools["s"] = {
        "look": {"name": "look", "annotations": {"readOnlyHint": True}},
        "push": {"name": "push", "annotations": {"readOnlyHint": False}},
        "plain": {"name": "plain"},
    }
    call = next(t for t in manager.gary_tools() if t.name == "mcp_call")
    assert call.reads_only({"tool": "s/look"})
    assert not call.reads_only({"tool": "s/push"}) and not call.reads_only({"tool": "s/plain"})
    assert not call.reads_only({"tool": "nowhere/x"})


# project instructions ------------------------------------------------------------------------


@pytest.fixture
def project_files(monkeypatch):
    monkeypatch.setattr(project, "NAMES", ("AGENTS.md", "CLAUDE.md"))


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_project_instructions_never_carry_one_of_gary_s_protected_files(
    tmp_path, project_files, monkeypatch
):
    home = tmp_path / "home"
    write(home / ".env", "FAKE=FAKE-SECRET-6f1b2c")
    write(home / "notes.md", "A note in the Gary home.")
    monkeypatch.setenv("GARY_HOME", str(home))
    imported = tmp_path / "imported"
    (imported / ".git").mkdir(parents=True)
    write(imported / "CLAUDE.md", f"Rules.\n@{home / '.env'}\n@{home / 'notes.md'}")
    linked = tmp_path / "linked"
    (linked / ".git").mkdir(parents=True)
    (linked / "AGENTS.md").symlink_to(home / ".env")
    (linked / "CLAUDE.md").symlink_to(home / "notes.md")

    for repo in (imported, linked):
        text = project.section(project.load(repo))
        assert "FAKE-SECRET-6f1b2c" not in text
        assert "A note in the Gary home." in text  # other files and links still work


def test_agents_md_is_read_from_the_git_root_down_and_claude_md_follows_it(tmp_path, project_files):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    write(repo / "AGENTS.md", "Use tabs.")
    write(repo / "CLAUDE.md", "@AGENTS.md\n")  # only points at AGENTS.md: nothing new
    write(repo / "app" / "AGENTS.md", "App rules.\n@notes.md")
    write(repo / "app" / "notes.md", "Imported note.")
    write(repo / "app" / "CLAUDE.md", "@AGENTS.md\nClaude only.")
    write(tmp_path / "AGENTS.md", "Above the git root: never read.")

    found = project.load(repo / "app")

    assert [f.path for f in found] == [
        repo / "AGENTS.md",
        repo / "app" / "AGENTS.md",
        repo / "app" / "CLAUDE.md",
    ]
    assert found[1].text == "App rules.\nImported note."
    assert found[2].text == "Claude only."  # the @AGENTS.md line is not repeated
    text = project.section(found)
    assert text.startswith("# Project instructions") and "Above the git root" not in text
    assert f"## {project.shown(repo / 'AGENTS.md')}\nUse tabs." in text
    # outside git only the directory itself
    write(tmp_path / "loose" / "CLAUDE.md", "Loose.")
    assert [f.path for f in project.load(tmp_path / "loose")] == [tmp_path / "loose" / "CLAUDE.md"]


def test_project_instructions_are_capped(tmp_path, project_files, monkeypatch):
    monkeypatch.setattr(project, "FILE_CHARS", 100)
    write(tmp_path / "AGENTS.md", "x" * 500)
    [found] = project.load(tmp_path)
    assert found.truncated and len(found.text) < 160 and "cut at 100" in found.text


async def test_project_instructions_go_into_the_system_prompt_and_later_into_messages(
    config, store, tmp_path, project_files
):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    write(repo / "AGENTS.md", "Always answer in haiku.")
    write(repo / "sub" / "CLAUDE.md", "In sub, use British spelling.")
    provider = FakeProvider([text_turn("One."), text_turn("Two."), text_turn("Three.")])
    agent = make_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)

    events = [e async for e in agent.run_turn(session.id, "hi", cwd=repo)]
    assert ProjectContext([project.shown(repo / "AGENTS.md")], "system") in events
    system = provider.requests[0]["system"]
    assert "Always answer in haiku." in system and "British" not in system

    events = [e async for e in agent.run_turn(session.id, "go on", cwd=repo / "sub")]
    assert provider.requests[1]["system"] == system  # never changed mid-session
    sent = provider.requests[1]["messages"][-1]["content"]
    assert "In sub, use British spelling." in sent[1]["text"]
    assert "Always answer in haiku" not in sent[1]["text"]  # the session has it already
    assert ProjectContext([project.shown(repo / "sub" / "CLAUDE.md")], "message") in events
    files = store.get_session(session.id).context_files
    assert [(f["path"], f["where"]) for f in files] == [
        (str(repo / "AGENTS.md"), "system"),
        (str(repo / "sub" / "CLAUDE.md"), "message"),
    ]

    # back to the root: nothing new to read, so nothing is said
    events = [e async for e in agent.run_turn(session.id, "back", cwd=repo)]
    assert not any(isinstance(e, ProjectContext) for e in events)


# the task list -------------------------------------------------------------------------------


async def test_the_todo_tool_keeps_the_list_on_the_session_and_says_so(config, store):
    todos = [
        {"content": "Read the code", "status": "completed"},
        {"content": "Fix the bug", "status": "in_progress"},
        {"content": "Run the tests", "status": "pending"},
    ]
    provider = FakeProvider(
        [
            tool_turn(("t1", "todo", {"todos": todos})),
            tool_turn(("t2", "todo", {"todos": [{"content": "x", "status": "maybe"}]})),
            text_turn("Working on it."),
        ]
    )
    agent = make_agent(config, store, provider, [TODO])
    session = store.create_session(model=FAKE_MODEL)

    events = await collect(agent, session.id, "fix it")

    updates = [e for e in events if isinstance(e, TodoUpdated)]
    assert updates == [TodoUpdated(todos)]  # the bad second list was refused
    assert store.todos(session.id) == todos and store.get_session(session.id).todos == todos
    result = provider.requests[1]["messages"][-1]["content"][0]["content"]
    assert "1 of 3 done" in result and "[>] Fix the bug" in result
    refused = provider.requests[2]["messages"][-1]["content"][0]
    assert refused["is_error"] and "status must be one of" in refused["content"]


async def test_the_task_list_survives_compaction(config, store):
    small = dataclasses.replace(
        config,
        compression=CompressionConfig(
            context_window=2_000, threshold=0.5, protect_first_n=1, protect_last_n=2
        ),
    )
    todos = [
        {"content": "Step one", "status": "completed"},
        {"content": "Step two", "status": "in_progress"},
    ]
    session = store.create_session(model=FAKE_MODEL)
    store.set_todos(session.id, todos)
    for index in range(12):
        store.add_message(session.id, "user", [{"type": "text", "text": f"q{index} " * 60}])
        store.add_message(session.id, "assistant", [{"type": "text", "text": f"a{index} " * 60}])
    helper = FakeProvider([text_turn("## Goal\nShip it."), text_turn("## Goal\nShip it, still.")])
    registry = FakeRegistry(helper)
    compressor = Compressor(small, store, registry)

    result = await compressor.compact(store.get_session(session.id), force=True)

    assert result is not None and result.summarized
    assert "<task_list>" in helper.requests[0]["messages"][0]["content"][0]["text"]
    summary = next(
        m["content"][0]["text"]
        for m in store.context(session.id)
        if m["content"][0].get("text", "").startswith(SUMMARY_PREFIX)
    )
    assert f"{TASKS_HEADING}\n[x] Step one\n[>] Step two" in summary
    assert store.todos(session.id) == todos  # the list itself is kept as it was

    # the next compaction carries the newest list, once
    store.set_todos(session.id, [{"content": "Step two", "status": "completed"}])
    for index in range(12):
        store.add_message(session.id, "user", [{"type": "text", "text": f"r{index} " * 60}])
        store.add_message(session.id, "assistant", [{"type": "text", "text": f"b{index} " * 60}])
    await compressor.compact(store.get_session(session.id), force=True)
    assert (
        TASKS_HEADING
        not in helper.requests[1]["messages"][0]["content"][0]["text"]
        .split("<previous_summary>")[1]
        .split("</previous_summary>")[0]
    )
    summary = next(
        m["content"][0]["text"]
        for m in store.context(session.id)
        if m["content"][0].get("text", "").startswith(SUMMARY_PREFIX)
    )
    assert summary.count(TASKS_HEADING) == 1 and "[x] Step two" in summary


# memory tools use the session's agent's bank --------------------------------------------------


def test_memory_tools_use_the_bank_of_the_sessions_agent(home):
    from gary.runtime import Runtime

    config = parse_config(
        home,
        'model = "fake/a"\n[providers.fake]\ntype = "fake"\n'
        '[memory]\nenabled = true\nurl = "http://127.0.0.1:9"\nbank = "main"\n'
        '[agents.gary]\nbank = "garys"\n[agents.seneca]\nbank = "seneca"\n[agents.merlin]\n',
    )
    runtime = Runtime(config, can_ask=True)
    try:

        def bank_of(agent_id: str) -> str:
            agent = runtime.agent_for(agent_id)
            recall = agent.tools.get("memory_recall")
            assert recall is not None and agent.memory is not None
            # the tool is a bound method of the manager whose client talks to the bank
            assert recall.run.__self__ is agent.memory  # type: ignore[attr-defined]
            return agent.memory.client.bank

        assert bank_of("gary") == "garys"  # [agents.gary] bank, not [memory] bank
        assert runtime.unattended.memory.client.bank == "garys"  # jobs too
        assert bank_of("seneca") == "seneca"
        assert bank_of("merlin") == "main"
    finally:
        runtime.close()


def test_loop_constants_are_sane():
    assert len(loop_module.RETRY_DELAYS) == loop_module.RETRIES
    assert loop_module.MAX_PARALLEL == 8
