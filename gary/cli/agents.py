"""``gary agents``: the agents in this Gary, with their model, tools and local tools."""

from __future__ import annotations

import argparse

from gary.config import load_config
from gary.strings import t


def _agents_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gary agents")
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("list")
    return parser


def agents_command(argv: list[str]) -> int:
    _agents_parser().parse_args(argv)
    config = load_config()
    for agent_id in config.agents:
        agent = config.agent(agent_id)
        tools = "all" if agent.tools is None else ", ".join(agent.tools) or "none"
        local = ", ".join(f"{s.name} ({s.kind})" for s in agent.local_tools)
        print(
            t(
                "agents.row",
                id=agent.id,
                name=agent.name,
                model=agent.model,
                tools=tools,
                prompt=agent.prompt or "-",
            )
            + (t("agents.local", tools=local) if local else "")
        )
    return 0
