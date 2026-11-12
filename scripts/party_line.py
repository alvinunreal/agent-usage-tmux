#!/usr/bin/env python3
"""One extra tmux status row listing running agents: `party_line.py` prints it, `configure` wires it."""

import os
from pathlib import Path
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
import party_data as party

SCRIPT = Path(__file__).resolve()
COLORS = {"waiting": "colour208", "done": "colour42", "working": "colour141", "idle": "colour240"}
LABELS = {"waiting": "◆ wait", "done": "✓ done", "working": "● busy", "idle": "○ idle"}


def escape(text: str) -> str:
    return text.replace("#", "##")


def cell(member: dict) -> str:
    """Status chip, agent name, then where it lives; the title only when it adds something."""
    chip = f"#[bg={COLORS[member['status']]},fg=colour16,bold] {LABELS[member['status']]} #[default]"
    place = f"{escape(member['session'])}:{member['window']}"
    title = escape(member["title"])
    extra = f" {title}" if title != member["agent"] else ""
    color = COLORS[member["status"]]
    return f"{chip} #[fg={color},bold]{member['agent']}#[nobold] #[fg=colour245]{place}{extra}#[default]"


def line(members: list[dict]) -> str:
    if not members:
        return " #[fg=colour245]no agents running#[default]"
    return " " + "   ".join(cell(member) for member in members)


def tmux(*arguments: str) -> str:
    return subprocess.run(["tmux", *arguments], capture_output=True, text=True, check=False).stdout.strip()


def configure() -> None:
    """Add the agents to the centre of the existing status line, keeping tabs left and stats right."""
    on = tmux("show-option", "-gqv", "@agent_party_line") == "on"
    tmux("set-option", "-gu", "status-format")  # whole array: unsetting one index would delete tmux's default row
    if not on:
        return
    command = f"python3 {shlex.quote(str(SCRIPT))}"
    default = tmux("show-option", "-gv", "status-format[0]")
    tmux("set-option", "-g", "status-format[0]", f"{default}#[nolist align=centre]#({command})")


def main() -> None:
    if sys.argv[1:] == ["configure"]:
        return configure()
    print(line(party.snapshot().get("members", [])))


if __name__ == "__main__":
    main()
