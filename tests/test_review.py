"""Review after build (gary/agent/review.py) and next steps as buttons (gary/tools/suggest.py,
gary/agent/gate.py): change detection in real git repos, the reviewer's answer, the fix rounds,
stopping, what is never reviewed, the suggest tool, the gate prompt and the config."""

from __future__ import annotations

import asyncio
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from gary.agent import gate, review
from gary.agent.approval import ApprovalPolicy
from gary.agent.events import (
    ReviewFinished,
    ReviewStarted,
    Suggestions,
    TurnDone,
    from_wire,
    to_wire,
)
from gary.agent.loop import Agent
from gary.agent.prompt import build_system_prompt
from gary.config import ConfigError, ReviewConfig, parse_config
from gary.configedit import ChangeError, ConfigEditor
from gary.processes import ProcessRegistry
from gary.tools import builtin_registry
from gary.tools.base import ToolContext, ToolRegistry
from gary.tools.suggest import MAX_LABEL, PROMPT_LINE, SUGGEST, check_steps
from tests.conftest import FAKE_MODEL, FakeRegistry, text_turn, tool_turn
from tests.test_agentic import RoutingProvider, _slow

REVIEWER = "Review this change"  # how the reviewer's first message starts


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)
    return done.stdout.decode()


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    (path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    _git(path, "add", ".")
    _git(path, "commit", "-qm", "start")
    return path


def _verdict(*findings: dict[str, Any]) -> list[Any]:
    fixable = any(f["severity"] in ("blocker", "should") for f in findings)
    answer = {"verdict": "fix" if fixable else "pass", "findings": list(findings)}
    return text_turn(json.dumps(answer))


BLOCKER = {
    "severity": "blocker",
    "file": "calc.py",
    "line": 2,
    "problem": "add subtracts",
    "fix": "+",
}
NIT = {"severity": "nit", "file": "calc.py", "line": 1, "problem": "no docstring", "fix": ""}


def _agent(config, store, provider, **review_settings: Any) -> Agent:
    settings = {"enabled": True, **review_settings}
    config = replace(config, review=ReviewConfig(**settings))
    tools = builtin_registry()
    tools.register(SUGGEST)
    agent = Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=tools,
        policy=ApprovalPolicy(mode="off"),
    )
    agent.processes = ProcessRegistry()
    return agent


async def _turn(agent: Agent, session_id: str, text: str, cwd: Path, **kwargs: Any) -> list[Any]:
    kwargs.setdefault("speaker", "owner")
    return [e async for e in agent.run_turn(session_id, text, cwd=cwd, **kwargs)]


def _provider(parent: list[list[Any]], reviewer: list[list[Any]] | None = None) -> RoutingProvider:
    """The reviewer's script first: its brief quotes the request, which names PARENT too."""
    return RoutingProvider({REVIEWER: reviewer or [], "PARENT": parent})


def _write(call: str, path: Path, text: str) -> list[Any]:
    return tool_turn((call, "write_file", {"path": str(path), "content": text}))


# --- change detection -------------------------------------------------------------------------


def test_a_repo_counts_as_changed_only_when_its_tree_or_head_moved(tmp_path):
    repo = _repo(tmp_path / "repo")
    ctx = ToolContext(cwd=repo)
    tracker = review.ChangeTracker()
    tracker.touch("write_file", {"path": "calc.py"}, ctx)
    tracker.touch("terminal", {"command": "ls"}, ctx)
    assert list(tracker.repos) == [repo.resolve()]
    assert tracker.changes() == []  # touched, not changed

    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "new.py").write_text("print('new')\n")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "calc.cpython-312.pyc").write_bytes(b"\0cache")
    (repo / "stray.pyc").write_bytes(b"\0")
    [change] = tracker.changes()
    assert change.files == ["calc.py", "new.py"]
    assert "-    return a + b" in change.diff and "+    return a - b" in change.diff
    assert "+print('new')" in change.diff and "new file (untracked)" in change.diff
    assert review.shown_files([change], repo) == ["calc.py", "new.py"]


def test_commits_made_in_the_turn_are_part_of_the_diff(tmp_path):
    repo = _repo(tmp_path / "repo")
    tracker = review.ChangeTracker()
    tracker.touch("terminal", {}, ToolContext(cwd=repo))
    (repo / "calc.py").write_text("def add(a, b):\n    return b + a\n")
    _git(repo, "commit", "-qam", "swap")
    [change] = tracker.changes()
    assert change.files == ["calc.py"] and "return b + a" in change.diff


def test_an_untracked_file_already_there_is_not_new_and_outside_a_repo_nothing_counts(tmp_path):
    repo = _repo(tmp_path / "repo")
    (repo / "notes.txt").write_text("old\n")
    tracker = review.ChangeTracker()
    tracker.touch("write_file", {"path": str(repo / "deep" / "x.py")}, ToolContext(cwd=tmp_path))
    assert tracker.changes() == []
    plain = tmp_path / "plain"
    plain.mkdir()
    other = review.ChangeTracker()
    other.touch("write_file", {"path": str(plain / "a.py")}, ToolContext(cwd=plain))
    (plain / "a.py").write_text("x = 1\n")
    assert other.repos == {} and other.changes() == []
    other.touch("read_file", {"path": str(repo / "calc.py")}, ToolContext(cwd=repo))
    assert other.repos == {}  # reading changes nothing


def test_the_brief_caps_the_diff_and_says_what_was_cut(tmp_path):
    big = review.RepoChange(tmp_path, ["a.py"], "+" + "x" * (review.DIFF_CHARS + 500))
    text = review.brief("make it", "made it", [big], tmp_path)
    assert text.startswith(REVIEWER)
    assert "## The user's request\nmake it" in text and "made it" in text and "- a.py" in text
    assert f"cut at {review.DIFF_CHARS} of {review.DIFF_CHARS + 501}" in text
    assert len(text) < review.DIFF_CHARS + 2000


# --- the reviewer's answer --------------------------------------------------------------------


def test_the_answer_is_parsed_robustly():
    verdict, findings = review.parse(json.dumps({"verdict": "fix", "findings": [BLOCKER, NIT]}))
    assert verdict == "fix" and [f["severity"] for f in findings] == ["blocker", "nit"]
    fenced = "Here it is:\n```json\n" + json.dumps({"verdict": "pass", "findings": [NIT]}) + "\n```"
    assert review.parse(fenced) == ("pass", [NIT])
    # the verdict follows the findings, whatever the reviewer wrote
    assert review.parse(json.dumps({"verdict": "fix", "findings": [NIT]}))[0] == "pass"
    odd = {"severity": "CRITICAL", "problem": "bad", "line": "x"}
    [finding] = review.parse(json.dumps({"findings": [odd, {"severity": "nit"}, "junk"]}))[1]
    assert finding == {"severity": "should", "file": "", "line": 0, "problem": "bad", "fix": ""}
    for garbage in ("Looks fine to me!", "", "{not json}", '{"findings": "none"}'):
        verdict, [only] = review.parse(garbage)
        assert verdict == "fix" and only["severity"] == "should"
        assert only["problem"].startswith("The reviewer's answer was not the JSON asked for")


def test_the_fix_message_lists_only_what_to_fix():
    text = review.fix_message(1, [BLOCKER, NIT])
    assert text.startswith("[Review]") and "round 1" in text
    assert "1. [blocker] calc.py:2: add subtracts" in text and "Fix: +" in text
    assert "docstring" not in text
    assert review.where({"file": "a.py", "line": 0}) == "a.py"


# --- the loop -----------------------------------------------------------------------------------


async def test_a_code_turn_is_reviewed_fixed_and_reviewed_again(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    target = repo / "calc.py"
    provider = _provider(
        [
            _write("w1", target, "def add(a, b):\n    return a - b\n"),
            text_turn("Done."),
            _write("w2", target, "def add(a, b):\n    return b + a\n"),
            text_turn("Fixed add."),
        ],
        [_verdict(BLOCKER, NIT), _verdict()],
    )
    agent = _agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, session.id, "PARENT make add", repo)

    reviews = [e for e in events if isinstance(e, ReviewStarted | ReviewFinished)]
    assert [type(e).__name__ for e in reviews] == [
        "ReviewStarted",
        "ReviewFinished",
        "ReviewStarted",
        "ReviewFinished",
    ]
    assert reviews[0] == ReviewStarted(1, ["calc.py"])
    assert reviews[1].verdict == "fix" and reviews[1].fixing and len(reviews[1].findings) == 2
    assert reviews[3].round == 2 and reviews[3].verdict == "pass" and not reviews[3].fixing
    assert isinstance(events[-1], TurnDone)
    assert sum(isinstance(e, TurnDone) for e in events) == 1  # one turn, as the clients see it

    # the reviewer saw the request, the answer and the diff, with read-only tools
    first = next(r for r in provider.requests if REVIEWER in json.dumps(r["messages"][0]))
    asked = first["messages"][0]["content"][0]["text"]
    assert "PARENT make add" in asked and "Done." in asked and "return a - b" in asked
    assert {t["name"] for t in first["tools"]} <= set(review.REVIEWER_TOOLS)
    assert "You are a code reviewer" in first["system"]
    assert "Earlier review rounds" not in asked
    # the second round knows what the first asked Gary to fix
    second = [r for r in provider.requests if REVIEWER in json.dumps(r["messages"][0])][-1]
    again = second["messages"][0]["content"][0]["text"]
    assert "## Earlier review rounds" in again and "[blocker] calc.py:2: add subtracts" in again
    assert "no docstring" not in again  # a nit was never sent to fix
    assert "return b + a" in again

    # stored: the fix message is Gary's (no speaker), marked; the cards are on the answers
    messages = store.messages(session.id)
    auto = [m for m in messages if m.get("meta", {}).get("auto") == review.AUTO_REVIEW]
    assert len(auto) == 1 and auto[0]["meta"]["round"] == 1 and auto[0]["meta"]["findings"] == 1
    assert auto[0]["content"][-1]["text"].startswith("[Review]")
    rounds = [r for m in messages for r in m.get("meta", {}).get("reviews", [])]
    assert [(r["round"], r["verdict"], r["fixing"]) for r in rounds] == [
        (1, "fix", True),
        (2, "pass", False),
    ]
    assert rounds[0]["files"] == ["calc.py"]
    typed = store.conn.execute(
        "SELECT speaker FROM messages WHERE session_id = ? AND role = 'user'", (session.id,)
    ).fetchall()
    assert [r["speaker"] for r in typed if r["speaker"]] == ["owner"]  # only the first


async def test_rounds_stop_at_max_rounds_and_nits_never_start_a_fix(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    provider = _provider(
        [_write("w1", repo / "calc.py", "x = 1\n"), text_turn("Done.")],
        [_verdict(BLOCKER)],
    )
    agent = _agent(config, store, provider, max_rounds=1)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, session.id, "PARENT one", repo)
    finished = [e for e in events if isinstance(e, ReviewFinished)]
    assert len(finished) == 1 and finished[0].verdict == "fix" and not finished[0].fixing
    assert provider.scripts["PARENT"] == []  # no fix turn

    provider = _provider(
        [_write("w1", repo / "calc.py", "x = 2\n"), text_turn("Done.")],
        [_verdict(NIT)],
    )
    agent = _agent(config, store, provider, max_rounds=3)
    other = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, other.id, "PARENT two", repo)
    [only] = [e for e in events if isinstance(e, ReviewFinished)]
    assert only.verdict == "pass" and not only.fixing and only.findings == [NIT]


async def test_two_fix_rounds_then_the_last_review_ends_it(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    target = repo / "calc.py"
    provider = _provider(
        [
            _write("w1", target, "a = 1\n"),
            text_turn("Done."),
            _write("w2", target, "a = 2\n"),
            text_turn("Fixed once."),
        ],
        [_verdict(BLOCKER), _verdict(BLOCKER)],
    )
    agent = _agent(config, store, provider, max_rounds=2)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, session.id, "PARENT go", repo)
    finished = [e for e in events if isinstance(e, ReviewFinished)]
    assert [(e.round, e.fixing) for e in finished] == [(1, True), (2, False)]
    assert provider.scripts == {REVIEWER: [], "PARENT": []}


async def test_no_change_no_review_and_off_means_off(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    provider = RoutingProvider(
        {"PARENT": [tool_turn(("r1", "read_file", {"path": "calc.py"})), text_turn("It adds.")]}
    )
    agent = _agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, session.id, "PARENT read it", repo)
    assert not any(isinstance(e, ReviewStarted | ReviewFinished) for e in events)
    assert len(provider.requests) == 2  # no reviewer

    provider = RoutingProvider(
        {"PARENT": [_write("w1", repo / "calc.py", "y = 1\n"), text_turn("Done.")]}
    )
    agent = _agent(config, store, provider, enabled=False)
    events = await _turn(agent, session.id, "PARENT write", repo)
    assert not any(isinstance(e, ReviewStarted) for e in events)


async def test_jobs_children_and_turns_nobody_typed_are_never_reviewed(config, store, tmp_path):
    agent = _agent(config, store, RoutingProvider({}))
    top = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    assert agent._reviews(top.id, "owner")
    assert agent._reviews(top.id, "channel:telegram:1")
    assert not agent._reviews(top.id, None)  # a background note
    assert not agent._reviews(top.id, "job:abc")
    job = store.create_job_session(
        job_id="j1", title="Job", model=FAKE_MODEL, cwd=str(tmp_path), profile="default"
    )
    assert not agent._reviews(job.id, "owner")
    child = store.create_child(parent=top, call_id="d1", model=FAKE_MODEL, cwd="", title="c")
    assert not agent._reviews(child.id, "owner")
    assert not agent.for_child()._reviews(top.id, "owner")  # a subagent never asks
    agent.interactive = False
    assert not agent._reviews(top.id, "owner")


async def test_a_failed_review_shows_its_error_and_the_turn_still_ends(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    provider = _provider(
        [_write("w1", repo / "calc.py", "z = 1\n"), text_turn("Done.")],
        [[RuntimeError("the reviewer's model is down")]],
    )
    agent = _agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    events = await _turn(agent, session.id, "PARENT go", repo)
    [finished] = [e for e in events if isinstance(e, ReviewFinished)]
    assert finished.verdict == "error" and finished.error and not finished.fixing
    assert isinstance(events[-1], TurnDone)


async def test_stopping_the_turn_stops_the_review(config, store, tmp_path):
    repo = _repo(tmp_path / "repo")
    provider = _provider(
        [_write("w1", repo / "calc.py", "q = 1\n"), text_turn("Done.")],
        [[_slow(30), *_verdict()]],
    )
    agent = _agent(config, store, provider)
    session = store.create_session(model=FAKE_MODEL, cwd=str(repo))
    seen: list[Any] = []

    async def run() -> None:
        async for event in agent.run_turn(session.id, "PARENT go", cwd=repo, speaker="owner"):
            seen.append(event)

    task = asyncio.create_task(run())
    for _ in range(100):
        if any(isinstance(e, ReviewStarted) for e in seen):
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not any(isinstance(e, ReviewFinished | TurnDone) for e in seen)
    assert {c.run_state for c in store.children(session.id)} == {"stopped"}
    assert provider.active == 0


# --- next steps ---------------------------------------------------------------------------------


def test_steps_are_checked():
    ok = check_steps([{"label": "  Run   the gate ", "prompt": "x", "action": "quality_gate"}])
    assert ok == [{"label": "Run the gate", "prompt": "x", "action": "quality_gate"}]
    assert isinstance(check_steps([{"label": "a", "prompt": "b"}] * 4), str)
    assert isinstance(check_steps([{"label": "x" * (MAX_LABEL + 1), "prompt": "b"}]), str)
    assert isinstance(check_steps([{"label": "a", "prompt": ""}]), str)
    assert isinstance(check_steps([{"label": "a", "prompt": "b", "action": "deploy"}]), str)
    assert isinstance(check_steps([]), str) and isinstance(check_steps("x"), str)


async def test_the_last_set_of_steps_comes_when_the_turn_ends(config, store, tmp_path):
    first = {"steps": [{"label": "One", "prompt": "one"}]}
    second = {
        "steps": [{"label": "Run the quality gate", "prompt": "calc", "action": "quality_gate"}]
    }
    provider = RoutingProvider(
        {
            "PARENT": [
                tool_turn(("s1", "suggest", first)),
                tool_turn(("s2", "suggest", second)),
                text_turn("Done."),
            ]
        }
    )
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    events = await _turn(agent, session.id, "PARENT go", tmp_path)
    assert isinstance(events[-1], TurnDone) and isinstance(events[-2], Suggestions)
    assert events[-2].steps == [{**second["steps"][0]}]
    assert sum(isinstance(e, Suggestions) for e in events) == 1
    results = provider.requests[1]["messages"][-1]["content"]
    assert results[0]["content"] == "shown"
    assert store.messages(session.id)[-1]["meta"]["suggestions"] == second["steps"]
    # a subagent has no buttons to offer
    assert agent.for_child().tools.get("suggest") is None


async def test_a_tapped_step_keeps_its_label_as_the_owners_words(config, store, tmp_path):
    provider = RoutingProvider({"GATE": [text_turn("All gates pass.")]})
    agent = _agent(config, store, provider, enabled=False)
    session = store.create_session(model=FAKE_MODEL, cwd=str(tmp_path))
    prompt = gate.expand("GATE the calc module", gate.QUALITY_GATE)
    await _turn(agent, session.id, prompt, tmp_path, label="Run the quality gate")
    sent = provider.requests[0]["messages"][0]["content"][-1]["text"]
    assert sent.startswith(gate.GATE_PROMPT) and sent.endswith("What to gate: GATE the calc module")
    row = store.conn.execute(
        "SELECT said, meta FROM messages WHERE session_id = ? AND role = 'user'", (session.id,)
    ).fetchone()
    assert row["said"] == "Run the quality gate"
    assert json.loads(row["meta"]) == {"label": "Run the quality gate"}
    assert store.get_session(session.id).title == "Run the quality gate"


def test_the_gate_prompt_is_fixed_and_generic():
    assert gate.expand("  just this  ", "") == "just this"
    assert gate.expand("", gate.QUALITY_GATE) == gate.GATE_PROMPT
    text = gate.expand("the login page", gate.QUALITY_GATE)
    assert text == f"{gate.GATE_PROMPT}\n\nWhat to gate: the login page"
    for gate_name in ("test", "review", "build", "smoke test", "delegate", "Never deploy"):
        assert gate_name in gate.GATE_PROMPT
    assert "—" not in gate.GATE_PROMPT


def test_the_prompt_line_is_there_only_with_the_tool():
    without = build_system_prompt(cwd=Path("/w"))
    with_it = build_system_prompt(cwd=Path("/w"), suggest=True)
    assert PROMPT_LINE not in without and PROMPT_LINE in with_it
    assert len(with_it) - len(without) == len(PROMPT_LINE) + 1
    spec = json.dumps(ToolRegistry([SUGGEST]).specs())
    assert len(spec) < 1500  # a cheap spec


def test_the_events_go_over_the_wire_and_back():
    for event in (
        ReviewStarted(1, ["a.py"]),
        ReviewFinished(2, "fix", [BLOCKER], "", True),
        Suggestions([{"label": "Deploy", "prompt": "deploy", "action": ""}]),
    ):
        wire = to_wire(event)
        assert from_wire(wire) == event
    assert to_wire(ReviewStarted(1, []))["type"] == "review_started"


# --- config -------------------------------------------------------------------------------------


def test_review_and_suggestions_config(tmp_path):
    base = parse_config(tmp_path, "")
    assert base.review == ReviewConfig(enabled=False, max_rounds=2, model="")
    assert base.suggestions.enabled is True
    on = parse_config(tmp_path, '[review]\nenabled = true\nmax_rounds = 3\nmodel = "a/b"\n')
    assert on.review == ReviewConfig(enabled=True, max_rounds=3, model="a/b")
    for bad in (
        "[review]\nenabled = 1\n",
        "[review]\nmax_rounds = 0\n",
        "[review]\nmax_rounds = 6\n",
        "[review]\nmax_rounds = true\n",
        '[review]\nmodel = "nope"\n',
        "[review]\nrounds = 2\n",
        '[suggestions]\nenabled = "yes"\n',
        "[suggestions]\nshow = true\n",
    ):
        with pytest.raises(ConfigError):
            parse_config(tmp_path, bad)


def test_review_and_suggestions_are_patched_with_comments_kept(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('# mine\nmodel = "fake/fake-1"\n\n[review]\nenabled = false # off for now\n')
    editor = ConfigEditor(tmp_path)
    editor.change({"review": {"enabled": True, "max_rounds": 3, "model": "fake/other"}})
    editor.change({"suggestions": {"enabled": False}})
    text = path.read_text()
    assert "# mine" in text and "# off for now" in text
    config = parse_config(tmp_path, text)
    assert config.review == ReviewConfig(enabled=True, max_rounds=3, model="fake/other")
    assert config.suggestions.enabled is False
    editor.change({"review": {"model": ""}})
    assert parse_config(tmp_path, path.read_text()).review.model == ""
    for bad in (
        {"review": {"max_rounds": 9}},
        {"review": {"model": "bare"}},
        {"review": {"colour": "red"}},
        {"review": {}},
        {"suggestions": {"enabled": "yes"}},
    ):
        with pytest.raises(ChangeError):
            editor.change(bad)
