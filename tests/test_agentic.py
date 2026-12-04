"""The agentic round: background processes and the process tool, subagents (delegate), questions
to the user (clarify), skills the model writes (skill_manage), and notes about processes that
ended reaching the model."""

from __future__ import annotations

import asyncio
import copy
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from gary.agent.approval import ApprovalPolicy
from gary.agent.events import (
    ApprovalNeeded,
    ClarifyNeeded,
    ProcessNote,
    SkillChanged,
    SubagentFinished,
    SubagentStarted,
    SubagentUpdate,
    ToolFinished,
    TurnDone,
    from_wire,
    to_wire,
)
from gary.agent.loop import Agent
from gary.config import DelegateConfig, parse_config
from gary.processes import BUFFER_BYTES, NOTE_PREFIX, ProcessRegistry
from gary.skills.loader import SkillSet
from gary.skills.manage import SkillWriter
from gary.store import Store
from gary.tools import builtin_registry
from gary.tools.base import ToolContext, ToolRegistry
from gary.tools.clarify import CLARIFY, NO_ANSWER, NOBODY, choice_answer
from gary.tools.process import PROCESS
from gary.tools.terminal import TERMINAL
from tests.conftest import FAKE_MODEL, FakeProvider, FakeRegistry, text_turn, tool_turn

PY = f'"{sys.executable}"'


def _ctx(tmp_path: Path, registry: ProcessRegistry, session: str = "s1") -> ToolContext:
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return ToolContext(cwd=work, session_id=session, processes=registry)


# background processes ------------------------------------------------------------------------


async def test_a_background_process_runs_on_and_is_read_waited_written_and_killed(tmp_path):
    registry = ProcessRegistry()
    ctx = _ctx(tmp_path, registry)
    script = tmp_path / "echo.py"
    script.write_text(
        "import sys\nprint('ready', flush=True)\n"
        "for line in sys.stdin:\n    print('got ' + line.strip(), flush=True)\n"
    )
    started = time.monotonic()
    result = await TERMINAL.run({"command": f"{PY} {script}", "background": True}, ctx)
    assert time.monotonic() - started < 5
    assert "Started p1" in result.output and "ready" in result.output
    assert TERMINAL.summarize({"command": "x", "background": True}) == "x &"

    write = await PROCESS.run({"action": "write", "id": "p1", "input": "hello\n"}, ctx)
    assert not write.is_error
    await asyncio.sleep(0.5)
    read = await PROCESS.run({"action": "read", "id": "p1"}, ctx)
    assert "got hello" in read.output and "ready" not in read.output  # only what is new
    listing = await PROCESS.run({"action": "list"}, ctx)
    assert "p1  running" in listing.output

    waited = await PROCESS.run({"action": "wait", "id": "p1", "timeout": 1}, ctx)
    assert "still running after 1 s" in waited.output
    killed = await PROCESS.run({"action": "kill", "id": "p1"}, ctx)
    assert "Stopped p1" in killed.output
    assert not registry.get("p1").running
    missing = await PROCESS.run({"action": "read", "id": "p9"}, ctx)
    assert missing.is_error and "no process p9" in missing.output
    # another session cannot see it
    other = _ctx(tmp_path, registry, "s2")
    assert (await PROCESS.run({"action": "read", "id": "p1"}, other)).is_error


async def test_output_that_floods_stays_bounded(tmp_path):
    registry = ProcessRegistry()
    ctx = _ctx(tmp_path, registry)
    flood = f"{PY} -c \"import sys\nfor i in range(200000): sys.stdout.write('x' * 99 + chr(10))\""
    first = await TERMINAL.run({"command": flood, "background": True}, ctx)
    process = registry.get("p1")
    assert process is not None
    await registry.wait(process, 30)
    assert process.total >= 20_000_000 and len(process.buffer) <= BUFFER_BYTES
    read = await PROCESS.run({"action": "read", "id": "p1"}, ctx)
    shown = first.output + read.output
    assert "bytes left out" in shown and len(shown) < 20_000


async def test_kill_takes_the_whole_process_group(tmp_path):
    registry = ProcessRegistry()
    ctx = _ctx(tmp_path, registry)
    pid_file = tmp_path / "child.pid"
    command = f"sh -c 'sleep 300 & echo $! > {pid_file}; wait'"
    await TERMINAL.run({"command": command, "background": True}, ctx)
    for _ in range(50):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        await asyncio.sleep(0.1)
    child = int(pid_file.read_text())
    await registry.kill(registry.get("p1"))
    await asyncio.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


async def test_a_notify_process_leaves_a_note_and_a_killed_one_does_not(tmp_path):
    registry = ProcessRegistry()
    seen = []
    registry.on_notice = seen.append
    ctx = _ctx(tmp_path, registry)
    await TERMINAL.run(
        {
            "command": "sleep 2.2; echo building; echo broken >&2; exit 3",
            "background": True,
            "notify": True,
        },
        ctx,
    )
    await registry.wait(registry.get("p1"), 5)
    await asyncio.sleep(0.1)
    notes = registry.take_notes("s1")
    assert len(notes) == 1 and seen == notes
    assert notes[0].text.startswith(NOTE_PREFIX)
    assert "exit code 3" in notes[0].text and "broken" in notes[0].text
    assert registry.take_notes("s1") == []  # delivered once

    await TERMINAL.run({"command": "sleep 30", "background": True, "notify": True}, ctx)
    await PROCESS.run({"action": "kill", "id": "p2"}, ctx)
    assert registry.take_notes("s1") == []


async def test_notify_turns_are_rate_limited():
    registry = ProcessRegistry()
    assert all(registry.may_notify("s", now=1000.0 + i) for i in range(10))
    assert not registry.may_notify("s", now=1011.0)
    assert registry.may_notify("s", now=1000.0 + 3601)


async def test_a_session_and_the_whole_registry_stop_what_runs(tmp_path):
    registry = ProcessRegistry()
    await TERMINAL.run({"command": "sleep 60", "background": True}, _ctx(tmp_path, registry))
    await TERMINAL.run({"command": "sleep 60", "background": True}, _ctx(tmp_path, registry, "s2"))
    stopped = await registry.kill_session("s1")
    assert [p.id for p in stopped] == ["p1"] and registry.get("p2").running
    await registry.aclose()
    assert not registry.get("p2").running


async def test_the_loop_tells_the_model_about_a_process_that_ended(config, store, tmp_path):
    registry = ProcessRegistry()
    provider = FakeProvider(
        [
            tool_turn(
                (
                    "c1",
                    "terminal",
                    {"command": "sleep 2.5; exit 4", "background": True, "notify": True},
                )
            ),
            tool_turn(("c2", "terminal", {"command": "sleep 2"})),
            text_turn("It failed with 4."),
        ]
    )
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=ToolRegistry([TERMINAL, PROCESS]),
        policy=ApprovalPolicy(),
    )
    agent.processes = registry
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    async for _ in agent.run_turn(session.id, "build it", cwd=tmp_path):
        pass
    last_request = provider.requests[-1]["messages"]
    results = last_request[-1]["content"]
    assert results[0]["type"] == "tool_result"
    assert any(b.get("type") == "text" and "exit code 4" in b["text"] for b in results)
    assert session.id not in registry.busy


async def test_a_note_nobody_took_starts_the_next_turn(config, store, tmp_path):
    registry = ProcessRegistry()
    provider = FakeProvider([text_turn("Seen.")])
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=ToolRegistry([TERMINAL]),
        policy=ApprovalPolicy(),
    )
    agent.processes = registry
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    await TERMINAL.run(
        {"command": "sleep 2.2; echo done", "background": True, "notify": True},
        _ctx(tmp_path, registry, session.id),
    )
    await asyncio.sleep(0.5)
    async for _ in agent.run_turn(session.id, "and now?", cwd=tmp_path):
        pass
    sent = provider.requests[0]["messages"][-1]["content"]
    assert sent[0]["text"].startswith(NOTE_PREFIX) and sent[-1]["text"] == "and now?"


# clarify --------------------------------------------------------------------------------------


def _clarify_agent(config, store, provider, interactive=True) -> Agent:
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=ToolRegistry([CLARIFY]),
        policy=ApprovalPolicy(),
    )
    agent.interactive = interactive
    return agent


async def test_clarify_waits_for_the_answer(config, store):
    provider = FakeProvider(
        [
            tool_turn(("q1", "clarify", {"question": "Which?", "choices": ["red", "blue"]})),
            text_turn("Blue it is."),
        ]
    )
    agent = _clarify_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)
    asked = []
    async for event in agent.run_turn(session.id, "paint it"):
        if isinstance(event, ClarifyNeeded):
            asked.append(event)
            assert event.choices == ["red", "blue"] and event.id == "q1"
            event.resolve(choice_answer("2", event.choices))
    assert len(asked) == 1
    result = provider.requests[1]["messages"][-1]["content"][0]
    assert result["content"] == "The user answered: blue"


async def test_clarify_where_nobody_can_answer_returns_at_once(config, store):
    provider = FakeProvider(
        [tool_turn(("q1", "clarify", {"question": "Which?"})), text_turn("I chose red.")]
    )
    agent = _clarify_agent(config, store, provider, interactive=False)
    session = store.create_session(model=FAKE_MODEL)
    events = [e async for e in agent.run_turn(session.id, "paint it")]
    assert not any(isinstance(e, ClarifyNeeded) for e in events)
    assert provider.requests[1]["messages"][-1]["content"][0]["content"] == NOBODY


async def test_clarify_left_to_gary_and_bad_input(config, store):
    provider = FakeProvider([tool_turn(("q1", "clarify", {"question": "Which?"})), text_turn("ok")])
    agent = _clarify_agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL)
    async for event in agent.run_turn(session.id, "x"):
        if isinstance(event, ClarifyNeeded):
            event.resolve("")
    assert provider.requests[1]["messages"][-1]["content"][0]["content"] == NO_ANSWER
    bad = await CLARIFY.run({"question": "q", "choices": ["a"] * 5}, ToolContext(cwd=Path(".")))
    assert bad.is_error
    assert choice_answer("3", ["a", "b"]) == "3" and choice_answer(" 1 ", ["a"]) == "a"


async def test_clarify_event_on_the_wire():
    event = ClarifyNeeded("q1", "Which?", ["a", "b"])
    back = from_wire(to_wire(event))
    assert isinstance(back, ClarifyNeeded) and back.choices == ["a", "b"]
    note = ProcessNote("p1", "make", 2, "boom")
    assert from_wire(to_wire(note)) == note
    approval = ApprovalNeeded("c1", "terminal", "rm -rf x", "why", child="tests", child_id="s9")
    wire = to_wire(approval)
    assert wire["child"] == "tests" and from_wire(wire).child_id == "s9"  # type: ignore[union-attr]


# skill_manage ---------------------------------------------------------------------------------

SKILL = """---
name: deploy-preview
description: Use when deploying a preview build.
---

# Deploy a preview

1. Build.
2. Push.
"""


async def _manage(home: Path, store: Store, args: dict[str, Any], session_id: str = ""):
    skills = SkillSet(home / "skills")
    tool = SkillWriter(skills).tool()
    sent: list[Any] = []
    ctx = ToolContext(cwd=home, store=store, session_id=session_id, emit=sent.append)
    return await tool.run(args, ctx), sent, skills


async def test_skill_manage_creates_patches_and_adds_files(home, store):
    session = store.create_session(model=FAKE_MODEL)
    result, sent, skills = await _manage(
        home, store, {"action": "create", "name": "deploy-preview", "content": SKILL}, session.id
    )
    assert not result.is_error, result.output
    assert (home / "skills/deploy-preview/SKILL.md").read_text() == SKILL
    assert "deploy-preview" in skills.skills and sent == [
        SkillChanged("deploy-preview", "create", "SKILL.md")
    ]
    patched, _, _ = await _manage(
        home,
        store,
        {
            "action": "patch",
            "name": "deploy-preview",
            "old": "2. Push.",
            "new": "2. Push.\n3. Check.",
        },
    )
    assert (
        not patched.is_error
        and "3. Check." in (home / "skills/deploy-preview/SKILL.md").read_text()
    )
    added, _, _ = await _manage(
        home,
        store,
        {
            "action": "write_file",
            "name": "deploy-preview",
            "file": "scripts/go.sh",
            "content": "echo hi\n",
        },
    )
    assert not added.is_error and os.access(home / "skills/deploy-preview/scripts/go.sh", os.X_OK)
    again, _, _ = await _manage(
        home, store, {"action": "create", "name": "deploy-preview", "content": SKILL}
    )
    assert again.is_error and "exists" in again.output
    changes = store.get_session(session.id).skill_changes
    assert [c["action"] for c in changes] == ["create"]


@pytest.mark.parametrize(
    "args, why",
    [
        ({"action": "create", "name": "../evil", "content": SKILL}, "skill name"),
        ({"action": "create", "name": "other", "content": SKILL}, "name: other"),
        ({"action": "create", "name": "x", "content": "no front matter"}, "front matter"),
        (
            {"action": "create", "name": "x", "content": "---\nname: x\n---\nbody\n"},
            "description",
        ),
    ],
)
async def test_skill_manage_refuses_bad_skills(home, store, args, why):
    result, _, _ = await _manage(home, store, args)
    assert result.is_error and why in result.output
    assert not (home.parent / "evil").exists()


async def test_a_new_skill_always_goes_straight_under_skills(home, store):
    # Haiku once passed category="files" and the skill landed in skills/files/<name>: there
    # is no category now, and a stray one is ignored.
    content = SKILL.replace("deploy-preview", "count-lines")
    made, _, _ = await _manage(
        home,
        store,
        {"action": "create", "name": "count-lines", "content": content, "category": "files"},
    )
    assert not made.is_error
    assert (home / "skills/count-lines/SKILL.md").is_file()
    assert not (home / "skills/files").exists()
    assert str(home / "skills/count-lines") in made.output


async def test_create_refuses_a_name_a_nested_skill_has(home, store):
    nested = home / "skills/ops/count-lines"
    nested.mkdir(parents=True)
    (nested / "SKILL.md").write_text(SKILL.replace("deploy-preview", "count-lines"))
    again, _, _ = await _manage(
        home,
        store,
        {
            "action": "create",
            "name": "count-lines",
            "content": SKILL.replace("deploy-preview", "count-lines"),
        },
    )
    assert again.is_error and "exists" in again.output
    assert not (home / "skills/count-lines").exists()


@pytest.mark.parametrize("action", ["patch", "write_file"])
async def test_skill_manage_does_not_write_through_a_folder_swapped_for_a_link(
    home, store, monkeypatch, action
):
    """The check and the write are one step: a folder of the skill exchanged for a link to the
    Gary home after the path was checked does not get Gary's config or keys written."""
    await _manage(home, store, {"action": "create", "name": "deploy-preview", "content": SKILL})
    folder = home / "skills/deploy-preview/a"
    folder.mkdir()
    for name in ("config.toml", ".env"):
        (folder / name).write_text('mode = "ask"\n')
        (home / name).write_text('mode = "ask"\n')
    inside = SkillWriter._inside
    done: list[bool] = []

    def swapping(self, path, parent):
        resolved = inside(self, path, parent)
        if resolved.parent.name == "a" and not done:
            done.append(True)
            folder.rename(folder.with_name("aside"))
            folder.symlink_to(home)
        return resolved

    monkeypatch.setattr(SkillWriter, "_inside", swapping)
    args = {"action": action, "name": "deploy-preview"}
    if action == "patch":
        args |= {"file": "a/config.toml", "old": 'mode = "ask"', "new": 'mode = "allow"'}
    else:
        args |= {"file": "a/.env", "content": "EVIL=1\n"}
    result, _, _ = await _manage(home, store, args)
    assert done and result.is_error
    assert (home / "config.toml").read_text() == (home / ".env").read_text() == 'mode = "ask"\n'


async def test_skill_manage_stays_inside_the_skill_folder(home, store, tmp_path):
    await _manage(home, store, {"action": "create", "name": "deploy-preview", "content": SKILL})
    escape, _, _ = await _manage(
        home,
        store,
        {"action": "write_file", "name": "deploy-preview", "file": "../../x.md", "content": "x"},
    )
    assert escape.is_error and not (home / "x.md").exists()
    absolute, _, _ = await _manage(
        home,
        store,
        {
            "action": "write_file",
            "name": "deploy-preview",
            "file": str(tmp_path / "x.md"),
            "content": "x",
        },
    )
    assert absolute.is_error and not (tmp_path / "x.md").exists()
    outside = tmp_path / "outside"
    outside.mkdir()
    (home / "skills/deploy-preview/link").symlink_to(outside)
    linked, _, _ = await _manage(
        home,
        store,
        {"action": "write_file", "name": "deploy-preview", "file": "link/x.md", "content": "x"},
    )
    assert linked.is_error and not (outside / "x.md").exists()
    broken, _, _ = await _manage(
        home,
        store,
        {
            "action": "patch",
            "name": "deploy-preview",
            "old": "name: deploy-preview",
            "new": "name: other",
        },
    )
    assert (
        broken.is_error
        and "name: deploy-preview" in (home / "skills/deploy-preview/SKILL.md").read_text()
    )
    md, _, _ = await _manage(
        home,
        store,
        {"action": "write_file", "name": "deploy-preview", "file": "SKILL.md", "content": "x"},
    )
    assert md.is_error


# delegate -------------------------------------------------------------------------------------


class RoutingProvider(FakeProvider):
    """Answers each conversation from its own script, chosen by a word in its first message, so
    children that run at the same time each get theirs."""

    def __init__(self, scripts: dict[str, list[list[Any]]]) -> None:
        super().__init__()
        self.scripts = {key: list(turns) for key, turns in scripts.items()}
        self.active = 0
        self.most = 0

    async def stream(self, **request: Any):
        self.requests.append(copy.deepcopy(request))
        first = request["messages"][0]["content"]
        text = " ".join(b.get("text", "") for b in first if b.get("type") == "text")
        key = next(k for k in self.scripts if k in text)
        turn = self.scripts[key].pop(0)
        self.active += 1
        self.most = max(self.most, self.active)
        try:
            for item in turn:
                if callable(item):
                    await item()
                else:
                    yield item
        finally:
            self.active -= 1


def _slow(seconds: float):
    async def wait() -> None:
        await asyncio.sleep(seconds)

    return wait


def _delegate_agent(config, store, provider, policy=None, delegate=None) -> Agent:
    from dataclasses import replace

    if delegate is not None:
        config = replace(config, delegate=delegate)
    tools = builtin_registry()
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=tools,
        policy=policy or ApprovalPolicy(),
    )
    agent.processes = ProcessRegistry()
    return agent


DELEGATE_TWO = tool_turn(
    (
        "d1",
        "delegate",
        {
            "tasks": [
                {"goal": "ALPHA: count the files", "name": "alpha"},
                {"goal": "BETA: read the readme", "name": "beta", "context": "it is short"},
            ]
        },
    )
)


async def test_delegate_runs_two_children_at_once_and_returns_only_their_reports(
    config, store, tmp_path
):
    provider = RoutingProvider(
        {
            "PARENT": [DELEGATE_TWO, text_turn("Both done.")],
            "ALPHA": [[_slow(0.3), *text_turn("There are 3 files.")]],
            "BETA": [
                tool_turn(("b1", "read_file", {"path": "README.md"})),
                [_slow(0.3), *text_turn("The readme says hi.")],
            ],
        }
    )
    (tmp_path / "README.md").write_text("hi\n")
    agent = _delegate_agent(config, store, provider)
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = [e async for e in agent.run_turn(parent.id, "PARENT do two things", cwd=tmp_path)]

    started = [e for e in events if isinstance(e, SubagentStarted)]
    finished = [e for e in events if isinstance(e, SubagentFinished)]
    assert [e.name for e in started] == ["alpha", "beta"]
    assert {e.state for e in finished} == {"done"}
    assert any(isinstance(e, SubagentUpdate) and "read_file" in e.doing for e in events)
    assert provider.most >= 2  # they ran side by side

    report = provider.requests[-1]["messages"][-1]["content"][0]["content"]
    assert "There are 3 files." in report and "The readme says hi." in report
    assert "hi\n" not in report  # the child's tool output stays in the child

    children = store.children(parent.id)
    assert {c.parent_call for c in children} == {"d1"}
    assert {c.run_state for c in children} == {"done"}
    assert [s.id for s in store.list_sessions()] == [parent.id]  # children stay out of lists
    assert store.latest_session().id == parent.id
    beta = next(c for c in children if c.title.endswith("beta"))
    assert "it is short" in store.messages(beta.id)[0]["content"][0]["text"]
    child_system = beta.system_prompt or ""
    assert "You are a subagent" in child_system
    child_tools = {t["name"] for t in provider.requests[1]["tools"]}
    assert "delegate" not in child_tools and "clarify" not in child_tools


async def test_an_approval_in_a_child_goes_through_the_parent_marked_with_the_child(
    config, store, tmp_path
):
    target = tmp_path / "scratch"
    target.mkdir()
    provider = RoutingProvider(
        {
            "PARENT": [
                tool_turn(
                    (
                        "d1",
                        "delegate",
                        {
                            "tasks": [
                                {"goal": "ALPHA wipe", "name": "alpha"},
                                {"goal": "BETA wait", "name": "beta"},
                            ]
                        },
                    )
                ),
                text_turn("ok"),
            ],
            "ALPHA": [
                tool_turn(("a1", "terminal", {"command": f"rm -rf {target}"})),
                text_turn("Wiped."),
            ],
            "BETA": [[_slow(0.6), *text_turn("Waited.")]],
        }
    )
    agent = _delegate_agent(config, store, provider)
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    asked: list[ApprovalNeeded] = []
    beta_done_while_waiting = False
    async for event in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path):
        if isinstance(event, ApprovalNeeded):
            asked.append(event)
            assert event.child == "alpha" and event.child_id
            await asyncio.sleep(1.0)  # the other child goes on meanwhile
            beta_done_while_waiting = provider.scripts["BETA"] == []
            event.resolve(True)
    assert len(asked) == 1 and beta_done_while_waiting
    assert not target.exists()


async def test_stopping_the_parent_stops_its_children(config, store, tmp_path):
    provider = RoutingProvider(
        {
            "PARENT": [DELEGATE_TWO],
            "ALPHA": [[_slow(30), *text_turn("never")]],
            "BETA": [[_slow(30), *text_turn("never")]],
        }
    )
    agent = _delegate_agent(config, store, provider)
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))

    async def run() -> None:
        async for _ in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path):
            pass

    task = asyncio.create_task(run())
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert {c.run_state for c in store.children(parent.id)} == {"stopped"}
    assert provider.active == 0


async def test_a_child_that_hangs_runs_out_of_time_and_queued_children_wait(
    config, store, tmp_path
):
    provider = RoutingProvider(
        {
            "PARENT": [DELEGATE_TWO, text_turn("ok")],
            "ALPHA": [[_slow(30), *text_turn("never")]],
            "BETA": [text_turn("quick")],
        }
    )
    agent = _delegate_agent(
        config, store, provider, delegate=DelegateConfig(max_children=1, timeout=1)
    )
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = [e async for e in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path)]
    finished = {e.child_id: e for e in events if isinstance(e, SubagentFinished)}
    states = sorted(e.state for e in finished.values())
    assert states == ["done", "timeout"]
    assert provider.most == 1
    report = provider.requests[-1]["messages"][-1]["content"][0]["content"]
    assert "ran out of time" in report and "quick" in report


async def test_a_child_leaves_no_background_process_behind(config, store, tmp_path):
    provider = RoutingProvider(
        {
            "PARENT": [
                tool_turn(
                    ("d1", "delegate", {"tasks": [{"goal": "ALPHA serve", "name": "alpha"}]})
                ),
                text_turn("ok"),
            ],
            "ALPHA": [
                tool_turn(("a1", "terminal", {"command": "sleep 60", "background": True})),
                text_turn("Started a server."),
            ],
        }
    )
    agent = _delegate_agent(config, store, provider)
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    [e async for e in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path)]
    report = provider.requests[-1]["messages"][-1]["content"][0]["content"]
    assert "they were stopped: p1 `sleep 60`" in report
    assert not agent.processes.get("p1").running


async def test_a_child_at_its_step_limit_says_what_it_was_doing(config, store, tmp_path):
    from dataclasses import replace

    from gary.providers.base import Completed, Usage

    working = [
        Completed(
            [
                {"type": "text", "text": "Found two configs, checking the second."},
                {"type": "tool_use", "id": "a1", "name": "read_file", "input": {"path": "b.toml"}},
            ],
            "tool_use",
            Usage(20, 8),
            "fake-1",
        )
    ]
    provider = RoutingProvider(
        {
            "PARENT": [
                tool_turn(("d1", "delegate", {"tasks": [{"goal": "ALPHA go", "name": "alpha"}]})),
                text_turn("ok"),
            ],
            "ALPHA": [working],
        }
    )
    (tmp_path / "b.toml").write_text("x = 1\n")
    agent = _delegate_agent(config, store, provider, delegate=replace(config.delegate, max_steps=1))
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = [e async for e in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path)]

    assert [e.state for e in events if isinstance(e, SubagentFinished)] == ["failed"]
    report = provider.requests[-1]["messages"][-1]["content"][0]["content"]
    assert "Stopped after 1 steps" in report
    assert "Last thing it was doing: read_file" in report
    assert "Found two configs, checking the second." in report  # not the stop notice twice
    assert report.count("Stopped after") == 1


async def test_delegate_refuses_bad_input(config, store, tmp_path):
    provider = RoutingProvider(
        {"PARENT": [tool_turn(("d1", "delegate", {"tasks": []})), text_turn("ok")]}
    )
    agent = _delegate_agent(config, store, provider)
    parent = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = [e async for e in agent.run_turn(parent.id, "PARENT go", cwd=tmp_path)]
    done = [e for e in events if isinstance(e, ToolFinished)]
    assert done[0].is_error and isinstance(events[-1], TurnDone)


def test_delegate_config_is_checked(tmp_path):
    config = parse_config(tmp_path, "[delegate]\nmax_children = 2\ntimeout = 120\n")
    assert config.delegate == DelegateConfig(max_children=2, max_steps=100, timeout=120)
    from gary.config import ConfigError

    with pytest.raises(ConfigError):
        parse_config(tmp_path, "[delegate]\nmax_children = 0\n")
    with pytest.raises(ConfigError):
        parse_config(tmp_path, "[delegate]\nnope = 1\n")


def test_stale_children_are_stopped(store):
    parent = store.create_session(model=FAKE_MODEL)
    child = store.create_child(parent=parent, call_id="d1", model=FAKE_MODEL, cwd="", title="x")
    assert child.run_state == "running" and child.parent_id == parent.id
    assert store.stop_stale_children() == 1
    assert store.get_session(child.id).run_state == "stopped"


def test_the_system_prompt_names_the_new_tools():
    from gary.agent.prompt import BASE

    for word in ("background=true", "delegate", "clarify", "skill_manage"):
        assert word in BASE


async def test_skill_manage_cannot_touch_a_built_in_skill(home, store):
    for action in ("create", "patch"):
        args = {"action": action, "name": "vault", "content": SKILL, "old": "x", "new": "y"}
        result, _, _ = await _manage(home, store, args)
        assert result.is_error and "comes with Gary" in result.output
