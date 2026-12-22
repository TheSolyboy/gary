from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from gary.agent.approval import ApprovalPolicy
from gary.agent.loop import Agent
from gary.config import Config, ProviderConfig, SecurityConfig
from gary.providers.base import Completed, TextDelta, Usage
from gary.store import Store
from gary.tools.base import Tool, ToolContext, ToolRegistry, ToolResult

FAKE_MODEL = "fake/fake-1"


class FakeProvider:
    """Plays back scripted turns and records every request it was given."""

    name = "fake"

    def __init__(self, turns: list[list[Any]] | None = None) -> None:
        self.turns = list(turns or [])
        self.requests: list[dict[str, Any]] = []
        # When set, a subagent's requests take their turns from here: with delegation in the
        # background a parent and its children ask at the same time, in no fixed order.
        self.child_turns: list[list[Any]] | None = None
        # The same for any other mark in the system prompt (the orchestrator and the sessions it
        # made ask at the same time): a request whose system prompt holds the mark takes its
        # turn from that list.
        self.routes: dict[str, list[list[Any]]] = {}

    async def stream(self, **request: Any):
        self.requests.append(copy.deepcopy(request))
        queue = self.turns
        system = str(request.get("system") or "")
        if self.child_turns is not None and SUBAGENT_MARK in system:
            queue = self.child_turns
        for mark, turns in self.routes.items():
            if mark in system:
                queue = turns
                break
        turn = queue.pop(0)
        if callable(turn):  # made when it is asked for (it may name what earlier turns made)
            turn = turn(request)
        for item in turn:
            if callable(item):
                await item()
            elif isinstance(item, Exception):
                raise item
            else:
                yield item

    async def aclose(self) -> None:
        pass


SUBAGENT_MARK = "## You are a subagent"


class FakeRegistry:
    def __init__(self, provider: FakeProvider, media: tuple[bool, bool] = (True, True)) -> None:
        self.provider = provider
        self.media = media  # (images, pdfs) the fake provider takes

    def resolve(self, spec: str):
        return self.provider, spec.partition("/")[2]

    def media_support(self, spec: str) -> tuple[bool, bool]:
        return self.media

    async def aclose(self) -> None:
        pass


# The trust check in the tests that are about something else: a separate "judge" model that
# always answers ask, so the agent's scripted turns stay the agent's. Tests of the check itself
# script their own checker (tests/test_trust.py).
JUDGE_REASON = "The test judge always asks."
# The tests' homes sit inside their work folders, and Landlock can't let a command create or
# remove entries in the folders on the way down to a Gary home; tests/test_sandbox.py checks the
# sandbox itself, the rest run without it.
JUDGE_TOML = (
    '\n[trust]\nmodel = "judge/always-ask"\n\n[providers.judge]\ntype = "judge"\n'
    "\n[security]\nsandbox = false\n"
    # the orchestrator is first in every list; its own tests turn it on (test_orchestrator.py)
    "\n[orchestrator]\nenabled = false\n"
)


class AskingJudge:
    name = "judge"

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    async def stream(self, **request: Any):
        self.requests.append(request)
        text = json.dumps({"decision": "ask", "reason": JUDGE_REASON})
        yield TextDelta(text)
        yield Completed([{"type": "text", "text": text}], "end_turn", Usage(30, 10), "always-ask")

    async def aclose(self) -> None:
        pass


@pytest.fixture(autouse=True)
def asking_judge(monkeypatch: pytest.MonkeyPatch) -> AskingJudge:
    from gary.providers import registry

    judge = AskingJudge()
    monkeypatch.setitem(registry.PROVIDER_TYPES, "judge", lambda config: judge)
    return judge


def text_turn(text: str, usage: Usage | None = None, stop_reason: str = "end_turn") -> list[Any]:
    return [
        TextDelta(text),
        Completed([{"type": "text", "text": text}], stop_reason, usage or Usage(10, 5), "fake-1"),
    ]


def tool_turn(*calls: tuple[str, str, dict[str, Any]], stop_reason: str = "tool_use") -> list[Any]:
    content = [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
    return [Completed(content, stop_reason, Usage(20, 8), "fake-1")]


class Recorder:
    """A stand-in tool that remembers what it was called with."""

    def __init__(self, name: str = "terminal", output: str = "done") -> None:
        self.calls: list[dict[str, Any]] = []
        self.output = output
        self.tool = Tool(
            name=name,
            description="test tool",
            input_schema={
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
                "additionalProperties": False,
            },
            run=self._run,
            summarize=lambda args: str(args.get("command", "")),
        )

    async def _run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.calls.append(args)
        return ToolResult(self.output)


@pytest.fixture(autouse=True)
def no_project_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run inside the repo, whose own AGENTS.md and CLAUDE.md would otherwise go into
    the system prompt of every session a test makes. Tests of that feature set NAMES back."""
    from gary.agent import project

    monkeypatch.setattr(project, "NAMES", ())


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "gary-home"
    monkeypatch.setenv("GARY_HOME", str(path))
    for key in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    return path


@pytest.fixture
def config(home: Path) -> Config:
    return Config(
        home=home,
        model=FAKE_MODEL,
        providers={"fake": ProviderConfig(name="fake", type="fake")},
        security=SecurityConfig(sandbox=False),  # see JUDGE_TOML
    )


@pytest.fixture
def store(config: Config):
    store = Store(config.db_path)
    yield store
    store.close()


@pytest.fixture
def ctx(tmp_path: Path) -> ToolContext:
    work = tmp_path / "work"
    work.mkdir()
    return ToolContext(cwd=work)


def make_agent(
    config: Config,
    store: Store,
    provider: FakeProvider,
    tools: list[Tool] | None = None,
    policy: ApprovalPolicy | None = None,
) -> Agent:
    return Agent(
        config=config,
        store=store,
        providers=FakeRegistry(provider),  # type: ignore[arg-type]
        tools=ToolRegistry(tools or []),
        policy=policy or ApprovalPolicy(),
    )


async def collect(agent: Agent, session_id: str, text: str, approve: bool | None = None):
    """Run a turn to the end. Approval requests are answered with ``approve``."""
    from gary.agent.events import ApprovalNeeded

    events = []
    async for event in agent.run_turn(session_id, text):
        events.append(event)
        if isinstance(event, ApprovalNeeded):
            assert approve is not None, "the turn asked for approval and the test gave no answer"
            event.resolve(approve)
    return events
