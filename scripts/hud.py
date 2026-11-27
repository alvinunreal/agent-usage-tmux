#!/usr/bin/env python3
"""Toggle the HUD - the one-line usage strip and the agent sidebar - in every window."""

import subprocess
import sys

sys.dont_write_bytecode = True

import party_sidebar
import usage_top

# The strip option carries the HUD state: both panes follow it, so one key keeps
# them in step instead of flipping each independently out of sync.
STRIP_OPTION = "@agent_usage_top"
SIDEBAR_OPTION = "@agent_party_sidebar"


def tmux(*arguments: str) -> str:
    return subprocess.run(
        ["tmux", *arguments], capture_output=True, text=True, check=False).stdout.strip()


def visible() -> bool:
    return tmux("show-option", "-gqv", STRIP_OPTION) == "on"


def toggle() -> None:
    state = "off" if visible() else "on"
    tmux("set-option", "-g", STRIP_OPTION, state)
    tmux("set-option", "-g", SIDEBAR_OPTION, state)
    usage_top.configure()
    party_sidebar.configure()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] != "toggle":
        raise SystemExit(f"unknown HUD action: {sys.argv[1]}")
    toggle()
