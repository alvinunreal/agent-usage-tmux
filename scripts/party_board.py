#!/usr/bin/env python3
"""Live board of running coding agents for a tmux popup: j/k move, Enter jumps to the pane, q closes."""

import os
import select
import subprocess
import sys
import termios
import time
import tty

sys.dont_write_bytecode = True
import party_data as party

COLORS = {"waiting": "38;5;208", "done": "38;5;42", "working": "38;5;141", "idle": "38;5;245"}
LABELS = {"waiting": "wait", "done": "done", "working": "busy", "idle": "idle"}


def clip(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(width - 1, 0)] + "…"


def render(members: list[dict], cursor: int, width: int, height: int) -> str:
    home = os.path.expanduser("~")
    lines = [f"\x1b[1m Agents\x1b[0m  {len(members)} running", ""]
    for index, member in enumerate(members):
        path = member["path"].replace(home, "~", 1)
        mark = "▶" if index == cursor else " "
        status = f"\x1b[{COLORS[member['status']]}m{LABELS[member['status']]:<4}\x1b[0m"
        where = f"{member['session']}:{member['window']} {member['title']}"
        row = f" {mark} {status} {member['agent']:<8} {clip(where, 22):<22} {clip(path, max(width - 46, 8))}"
        lines.append(f"\x1b[7m{row}\x1b[0m" if index == cursor else row)
    if not members:
        lines.append(" No agents found in tmux panes.")
    lines += ["", " j/k move   Enter jump   q close"]
    return "\x1b[H\x1b[J" + "\r\n".join(lines[:height])


SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ICONS = {"waiting": "◆", "done": "✓", "idle": "○", "working": "●"}
DIM, BOLD, RESET = "\x1b[2m", "\x1b[1m", "\x1b[0m"


def icon(status: str, now: float | None = None) -> str:
    """Static glyph; busy rows pass `now` to spin. The header omits it so counts line up."""
    glyph = SPINNER[int(now * 10) % len(SPINNER)] if status == "working" and now else ICONS[status]
    return f"\x1b[{COLORS[status]};1m{glyph}{RESET}"


def short_path(path: str, home: str) -> str:
    return "~" if path == home else os.path.basename(path.rstrip("/")) or "/"


def render_compact(members: list[dict], width: int, height: int, now: float | None = None) -> str:
    """Tree sidebar: session > window > agent, status as a colored icon (spinner while working)."""
    now = time.time() if now is None else now
    home = os.path.expanduser("~")
    lines: list[str] = []
    tree: dict[str, dict[str, list[dict]]] = {}
    for member in sorted(members, key=lambda m: (m["session"], int(m["window"] or 0), m["pane"])):
        tree.setdefault(member["session"], {}).setdefault(member["window"], []).append(member)
    for session, windows in tree.items():
        lines.append(f" {BOLD}▾ {clip(session, width - 5)}{RESET}")
        for position, (window, agents) in enumerate(windows.items()):
            last = position == len(windows) - 1
            here = any(m["visible"] for m in agents)
            branch, trunk = ("└─", "   ") if last else ("├─", "│  ")
            title = clip(f"{window} {agents[0]['title']}", width - 8)
            style = BOLD if here else ""
            lines.append(f" {DIM}{branch}{RESET} {style}{title}{RESET}{' ◀' if here else ''}")
            for agent in agents:
                path = clip(short_path(agent["path"], home), max(width - 16 - len(agent["agent"]), 6))
                lines.append(f" {DIM}{trunk}{RESET} {icon(agent['status'], now)} "
                             f"\x1b[{COLORS[agent['status']]}m{agent['agent']}{RESET} {DIM}{path}{RESET}")
        lines.append("")
    if not members:
        lines.append(f" {DIM}no agents running{RESET}")
    lines = [line[1:] if line.startswith(" ") else line for line in lines]  # flush left, like the usage strip
    body = "\x1b[K\r\n".join(lines[:height])
    return "\x1b[H" + body + "\x1b[K\x1b[J"


def jump(member: dict) -> None:
    target = f"{member['session']}:{member['window']}"
    subprocess.run(["tmux", "switch-client", "-t", target], check=False)
    subprocess.run(["tmux", "select-window", "-t", target], check=False)
    subprocess.run(["tmux", "select-pane", "-t", member["pane"]], check=False)


def read_key(timeout: float) -> str:
    if not select.select([sys.stdin], [], [], timeout)[0]:
        return ""
    key = os.read(sys.stdin.fileno(), 8).decode(errors="ignore")
    if key in ("\x1b[A", "\x1bOA"):
        return "k"
    if key in ("\x1b[B", "\x1bOB"):
        return "j"
    return "q" if key == "\x1b" else key[:1]


def sidebar() -> None:
    sys.stdout.write("\x1b[?25l\x1b[2J")
    last = ""
    try:
        while True:
            size = os.get_terminal_size()
            members = party.snapshot(max_age=1).get("members", [])
            frame = render_compact(members, size.columns, size.lines)
            if frame != last:  # the spinner changes the frame; idle sidebars stay still
                sys.stdout.write(frame)
                sys.stdout.flush()
                last = frame
            time.sleep(0.2)
    finally:
        sys.stdout.write("\x1b[?25h")


def main() -> None:
    if "--sidebar" in sys.argv:
        return sidebar()
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    cursor, pane = 0, None
    try:
        tty.setcbreak(fd)
        sys.stdout.write("\x1b[?25l\x1b[?1049h")
        while True:
            members = party.snapshot(max_age=1).get("members", [])
            ids = [m["pane"] for m in members]
            if pane in ids:
                cursor = ids.index(pane)  # keep the selection on its agent while the order changes
            cursor = min(cursor, max(len(members) - 1, 0))
            size = os.get_terminal_size()
            sys.stdout.write(render(members, cursor, size.columns, size.lines))
            sys.stdout.flush()
            key = read_key(1)
            if key in ("q", "\x03"):
                return
            if key == "j" and members:
                cursor = min(cursor + 1, len(members) - 1)
            elif key == "k":
                cursor = max(cursor - 1, 0)
            elif key in ("\r", "\n") and members:
                jump(members[cursor])
                return
            pane = members[cursor]["pane"] if members else None
    finally:
        sys.stdout.write("\x1b[?1049l\x1b[?25h")
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


if __name__ == "__main__":
    main()
