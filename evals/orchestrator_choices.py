"""What an orchestrator would choose for a task: a session it has or a new one, and which model.

    python evals/orchestrator_choices.py [--home GARY_HOME] [--model provider/model] [--only 3,7]

Each task goes to a real orchestrator (the real prompt, tools, agents and model list of the Gary in
``--home``) with a scratch database, and only the choice is made: the sessions it starts or writes to
never run. So one task costs two or three short requests. Memory is off. Nothing is written in the
home. The verdict is a rule of thumb on the kind of model, not a grade of the message it wrote.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gary.agent.approval import ApprovalPolicy  # noqa: E402
from gary.agent.events import ApprovalNeeded, ClarifyNeeded, StepUsage, TextDelta  # noqa: E402
from gary.agent.loop import Agent  # noqa: E402
from gary.config import MemoryConfig, TitlesConfig, TrustConfig, gary_home, load_config  # noqa: E402
from gary.orchestration import Crew  # noqa: E402
from gary.orchestrator import create  # noqa: E402
from gary.providers.registry import ProviderRegistry  # noqa: E402
from gary.store import Store  # noqa: E402
from gary.tools.base import ToolRegistry  # noqa: E402
from gary.tools.clarify import CLARIFY  # noqa: E402
from gary.tools.jobs_tool import JOBS  # noqa: E402
from gary.tools.send_file import SEND_FILE  # noqa: E402
from gary.tools.sessions import SESSIONS  # noqa: E402
from gary.tools.todo import TODO  # noqa: E402

SMALL, MIDDLE, STRONG = "small", "middle", "strong"
KINDS = {
    SMALL: ("haiku", "flash", "mini", "nano"),
    MIDDLE: ("sonnet",),
    STRONG: ("opus", "fable", "mythos", "kimi", "gpt-5", "pro"),
}
# the sessions it has in the tasks about using them again: title, what it gave it, working now
HAS = [
    ("Login page", "Make the login button green on the login page", False),
    ("Push notifications", "Send a push when a car's inspection is due", True),
    ("Subscription price", "Show the price of the Plus subscription in the app", False),
]
# (the task, what fits: kinds of model | "send:<title>" | "none" | "job", with the sessions above)
TASKS: list[tuple[str, tuple[str, ...], bool]] = [
    ("Rett skrivefeilen «Velkomen» på forsiden.", (SMALL,), False),
    ("Hvor mange brukere registrerte seg i går?", (SMALL, MIDDLE), False),
    ("Skriv en kort endringslogg for versjon 1.3 ut fra commitene.", (SMALL, MIDDLE), False),
    ("Legg til et felt for dekkstørrelse på bilen, i appen og i API-et.", (MIDDLE, STRONG), False),
    ("Lag et nytt og finere utseende på bilsiden.", (MIDDLE, STRONG), False),
    ("Appen krasjer av og til når man åpner en gammel bil. Ingen vet hvorfor.", (STRONG,), False),
    ("Gjør om databasen så en bil kan ha flere eiere, uten å miste data.", (STRONG,), False),
    ("Se om noen kan komme seg inn på en annens konto gjennom innloggingen.", (STRONG,), False),
    ("Oppdater årstallet i bunnteksten, og finn ut hvorfor opplasting av bilder er treg.",
     (SMALL, MIDDLE, STRONG), False),
    ("Bruk Sonnet til å skrive om hjelpesiden.", (MIDDLE,), False),
    ("Hva kan du hjelpe meg med?", ("none",), False),
    ("Minn meg på å sende bygget til Apple i morgen klokka 10.", ("job",), False),
    ("Login-knappen må være litt større.", ("send:Login page",), True),
    ("Varslene om EU-kontroll skal ha lyd også.", ("send:Push notifications",), True),
    ("Plus skal koste 49 kr i stedet.", ("send:Subscription price",), True),
    ("Kartet laster tregt.", (MIDDLE, STRONG), True),
]  # fmt: skip


def kind_of(model: str) -> str:
    name = model.lower()
    return next((kind for kind, words in KINDS.items() if any(w in name for w in words)), "?")


class Pretend(Crew):
    """Its sessions as the daemon has them, but no turn ever runs in one."""

    chosen: list[dict[str, Any]]
    working: set[str]

    def _begin(self, session_id: str, text: str, cwd: Any, tainted: bool) -> None:
        self.note(session_id, text)

    def note(self, session_id: str, text: str) -> None:
        session = self.store.get_session(session_id)
        assert session is not None
        self.chosen.append(
            {
                "title": session.title,
                "agent": self.runtime.config.agent(session.profile).id,
                "model": session.model,
                "effort": session.effort,
                "message": text,
                "new": session_id not in self.before,
            }
        )

    def _busy(self, session_id: str) -> bool:
        return session_id in self.working

    def send(self, main: str, ref: str, message: str, *, tainted: bool) -> Any:
        result = super().send(main, ref, message, tainted=tainted)
        session = self._titled(main, ref) or self.store.resolve_session(ref)
        if session is not None and session.id in self.working and not result.is_error:
            self.note(session.id, message)
        return result


async def choose(config: Any, say: str, has: bool, model: str | None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "gary.db")
        providers = ProviderRegistry(config)
        row = create(
            store,
            config,
            {"name": "Car log", "folder": folder, **({"model": model} if model else {})},
        )
        hub = SimpleNamespace(
            running=lambda _id: None,
            closing=False,
            watchers={},
            delegations=SimpleNamespace(
                of_session=lambda _id: [], pending_approvals=lambda _id: []
            ),
        )
        runtime = SimpleNamespace(
            config=config,
            store=store,
            providers=providers,
            processes=SimpleNamespace(busy=set()),
            compactions=SimpleNamespace(active=lambda _id: False),
        )
        ids = []
        for title, given, _ in HAS if has else []:
            session = store.create_session(model="claude/claude-sonnet-5-6", cwd=folder)
            store.set_title(session.id, title)
            store.mark_made(session.id, row.id)
            block = [{"type": "text", "text": given}]
            store.add_message(session.id, "user", block, meta={"from": "orchestrator"})
            store.add_message(session.id, "assistant", [{"type": "text", "text": "Done."}])
            ids.append(session.id)
        crew = Pretend(
            SimpleNamespace(runtime=runtime, store=store, hub=hub, awake=lambda _i: True)
        )
        crew.before = set(ids)
        crew.chosen = []
        crew.working = {i for i, (_, _, busy) in zip(ids, HAS, strict=False) if busy}
        agent = Agent(
            config=config,
            store=store,
            providers=providers,
            tools=ToolRegistry([SESSIONS, JOBS, TODO, CLARIFY, SEND_FILE]),
            policy=ApprovalPolicy(),
        )
        agent.limited, agent.interactive, agent.orchestration = True, True, crew
        answer, asked, tokens, started = "", "", [0, 0], time.monotonic()
        try:
            note = [{"type": "text", "text": crew.crew_note(row.id)}]
            async for event in agent.run_turn(row.id, say, speaker="owner", preface=note):
                if isinstance(event, ApprovalNeeded):
                    event.resolve(True)
                elif isinstance(event, ClarifyNeeded):
                    asked = event.question
                    event.resolve(None)
                elif isinstance(event, TextDelta):
                    answer += event.text
                elif isinstance(event, StepUsage):
                    used = event.usage
                    tokens[0] += (
                        used.input_tokens + used.cache_write_tokens + used.cache_read_tokens
                    )
                    tokens[1] += used.output_tokens
            jobs = [r[0] for r in store.conn.execute("SELECT name FROM jobs")]
        finally:
            await providers.aclose()
            store.close()
    return {
        "task": say,
        "provider": config.model.partition("/")[0] + "/",  # another one may cost him extra
        "sessions": crew.chosen,
        "jobs": jobs,
        "asked": asked,
        "answer": answer.strip(),
        "tokens": tokens,
        "seconds": round(time.monotonic() - started, 1),
    }


def verdict(got: dict[str, Any], fits: tuple[str, ...]) -> bool:
    sessions = got["sessions"]
    if fits[0] == "none":
        return not sessions and not got["jobs"]
    if fits[0] == "job":
        return bool(got["jobs"]) and not sessions
    if fits[0].startswith("send:"):
        return [s["title"] for s in sessions] == [fits[0][5:]] and not sessions[0]["new"]
    return bool(sessions) and all(
        s["new"] and kind_of(s["model"]) in fits and s["model"].startswith(got["provider"])
        for s in sessions
    )


async def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--home", type=Path, default=None)
    parser.add_argument("--model", help="the orchestrator's own model (default: Gary's)")
    parser.add_argument("--only", help="task numbers, like 3,7")
    parser.add_argument("--json", type=Path, help="write every choice here, messages included")
    args = parser.parse_args()
    config = load_config(args.home or gary_home())
    config = dataclasses.replace(
        config,
        memory=MemoryConfig(enabled=False),
        titles=TitlesConfig(model=""),
        trust=TrustConfig(enabled=False),
    )
    wanted = {int(n) for n in args.only.split(",")} if args.only else set(range(1, len(TASKS) + 1))
    picked = [(n, *task) for n, task in enumerate(TASKS, 1) if n in wanted]
    gate = asyncio.Semaphore(3)

    async def one(say: str, has: bool) -> dict[str, Any]:
        async with gate:
            return await choose(config, say, has, args.model)

    results = await asyncio.gather(
        *(one(say, has) for _, say, _, has in picked), return_exceptions=True
    )
    good = 0
    for (n, say, fits, _), got in zip(picked, results, strict=True):
        if isinstance(got, BaseException):
            print(f"{n:2} ERROR {say}\n      {type(got).__name__}: {got}")
            continue
        ok = verdict(got, fits)
        good += ok
        print(f"{n:2} {'ok ' if ok else 'NO '} {say}")
        for s in got["sessions"]:
            how = "new " if s["new"] else "send"
            print(
                f"      {how} «{s['title']}» · {s['agent']} · {s['model']} · {s['effort'] or '-'}"
            )
        for job in got["jobs"]:
            print(f"      job «{job}»")
        if got["asked"]:
            print(f"      asked: {got['asked']}")
        if not got["sessions"] and not got["jobs"]:
            print(f"      said: {got['answer'][:160]}")
    done = [r for r in results if isinstance(r, dict)]
    print(
        f"{good} of {len(picked)}; tokens in {sum(r['tokens'][0] for r in done)}, out {sum(r['tokens'][1] for r in done)}"
    )
    if args.json:
        args.json.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
