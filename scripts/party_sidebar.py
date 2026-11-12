#!/usr/bin/env python3
"""Keep a narrow agent-board sidebar in every tmux window: configure | ensure | toggle."""

import fcntl
from pathlib import Path
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
from party_data import cache_directory

SCRIPT = Path(__file__).resolve()
BOARD = SCRIPT.with_name("party_board.py")
HOOKS = ("after-new-session", "after-new-window", "after-kill-pane", "pane-exited")
WIDTH = 34


def tmux(*arguments: str) -> str:
    return subprocess.run(
        ["tmux", *arguments], capture_output=True, text=True, check=False).stdout.strip()


def enabled() -> bool:
    return tmux("show-option", "-gqv", "@agent_party_sidebar") == "on"


def configure() -> None:
    command = shlex.join(["python3", str(SCRIPT), "ensure"])
    for hook in HOOKS:
        if enabled():
            tmux("set-hook", "-g", f"{hook}[1901]", f"run-shell -b {shlex.quote(command)}")
        else:
            tmux("set-hook", "-gu", f"{hook}[1901]")
    ensure()


def toggle() -> None:
    tmux("set-option", "-g", "@agent_party_sidebar", "off" if enabled() else "on")
    configure()


def ensure() -> None:
    with (cache_directory() / "sidebar.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        on = enabled()
        windows: dict[str, list[tuple[str, bool, bool]]] = {}
        rows = tmux("list-panes", "-a", "-F",
                    "#{window_id} #{pane_id} #{?@agent_party_sidebar_pane,1,0} #{?@agent_usage_header,1,0}")
        for line in rows.splitlines():
            window, pane, sidebar, header = line.split()
            windows.setdefault(window, []).append((pane, sidebar == "1", header == "1"))
        for window, panes in windows.items():
            sidebars = [pane for pane, sidebar, _ in panes if sidebar]
            mains = [pane for pane, sidebar, header in panes if not sidebar and not header]
            if not on:
                for pane in sidebars:
                    tmux("kill-pane", "-t", pane)
            elif not mains:
                tmux("kill-window", "-t", window)  # only helper panes are left
            elif not sidebars:
                pane = tmux("split-window", "-hbd", "-l", str(WIDTH), "-t", mains[0], "-P", "-F", "#{pane_id}",
                            "python3", str(BOARD), "--sidebar")
                tmux("set-option", "-p", "-t", pane, "@agent_party_sidebar_pane", "1")
            else:
                for pane in sidebars[1:]:
                    tmux("kill-pane", "-t", pane)


def main() -> None:
    {"configure": configure, "ensure": ensure, "toggle": toggle}[sys.argv[1] if len(sys.argv) > 1 else "ensure"]()


if __name__ == "__main__":
    main()
