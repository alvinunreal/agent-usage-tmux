#!/usr/bin/env python3
"""Read-only view of the coding agents running in tmux panes, shared by the party board."""

import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import zlib

AGENTS = {
    "claude": "claude", "codex": "codex", "copilot": "copilot",
    "opencode": "opencode", "agy": "agy", "grok": "grok",
}
WRAPPERS = ("node", "bun", "deno")
FIELDS = ("session_name", "window_id", "window_index", "window_name", "window_active",
          "session_attached", "pane_id", "pane_active", "pane_pid", "pane_current_path")
SEPARATOR = "|@party@|"
ACTIVE_SECONDS = 4
CACHE_SECONDS = 2
# Prompts that block an agent until a human answers, checked on the last screen lines.
WAITING = re.compile(
    r"\(y/n\)|\[y/n\]|do you want to|requesting permission|allow once|approve|"
    r"press enter to confirm|waiting for (your )?(input|approval)", re.I)
ORDER = {"waiting": 0, "done": 1, "working": 2, "idle": 3}


def run(*arguments: str, timeout: float = 3) -> str:
    try:
        return subprocess.run(arguments, capture_output=True, text=True, timeout=timeout,
                              env=dict(os.environ, LC_ALL="C"), check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def parse_panes(text: str) -> list[dict]:
    rows = (line.split(SEPARATOR) for line in text.splitlines())
    return [dict(zip(FIELDS, row)) for row in rows if len(row) == len(FIELDS)]


def parse_processes(text: str) -> dict[str, tuple[str, list[str]]]:
    """`ps -axo pid=,ppid=,args=` -> {pid: (ppid, argv)}."""
    table = {}
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit():
            table[parts[0]] = (parts[1], parts[2].split())
    return table


def agent_kind(argv: list[str]) -> str | None:
    if not argv:
        return None
    names = [os.path.basename(argv[0])]
    if names[0] in WRAPPERS and len(argv) > 1:
        names.append(os.path.basename(argv[1]))
    return next((AGENTS[name] for name in names if name in AGENTS), None)


def pane_agent(pane_pid: str, table: dict, depth: int = 4) -> str | None:
    """Agent running in a pane: the pane process or one of its descendants."""
    level = [pane_pid]
    for _ in range(depth):
        for pid in level:
            if pid in table and (kind := agent_kind(table[pid][1])):
                return kind
        level = [pid for pid, (parent, _) in table.items() if parent in level]
        if not level:
            return None
    return None


def screen_state(screen: str, previous, now: float) -> tuple[str, list]:
    """Status from the screen alone: a blocking prompt waits, a changing screen works.

    `previous` is the stored [digest, changed_at]; only a CRC32 of each screen is kept.
    """
    digest = zlib.crc32(screen.encode())
    changed_at = now if not previous or previous[0] != digest else previous[1]
    tail = [line for line in screen.splitlines() if line.strip()][-15:]
    if any(WAITING.search(line) for line in tail):
        status = "waiting"
    elif previous and now - changed_at < ACTIVE_SECONDS:
        status = "working"
    else:
        status = "idle"
    return status, [digest, changed_at]


def cache_directory() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    path = base / "agent-usage-tmux"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def collect(previous: dict, now: float) -> dict:
    panes = parse_panes(run("tmux", "list-panes", "-a", "-F", SEPARATOR.join(f"#{{{f}}}" for f in FIELDS)))
    table = parse_processes(run("ps", "-axo", "pid=,ppid=,args="))
    screens, members = {}, []
    for pane in panes:
        kind = pane_agent(pane["pane_pid"], table)
        if not kind:
            continue
        status, screens[pane["pane_id"]] = screen_state(
            run("tmux", "capture-pane", "-p", "-t", pane["pane_id"]),
            previous.get("screens", {}).get(pane["pane_id"]), now)
        members.append({
            "pane": pane["pane_id"], "agent": kind, "status": status,
            "session": pane["session_name"], "window": pane["window_index"],
            "window_id": pane["window_id"],
            "title": pane["window_name"], "path": pane["pane_current_path"],
            "visible": pane["window_active"] == "1" and pane["pane_active"] == "1"
                       and pane["session_attached"] not in ("", "0"),
        })
    unseen = set(previous.get("unseen", []))
    old = {m["pane"]: m["status"] for m in previous.get("members", [])}
    for member in members:
        if member["status"] == "working":
            unseen.discard(member["pane"])
        elif old.get(member["pane"]) == "working" and not member["visible"]:
            unseen.add(member["pane"])  # finished while nobody was looking
        if member["visible"]:
            unseen.discard(member["pane"])
        if member["status"] == "idle" and member["pane"] in unseen:
            member["status"] = "done"
    unseen &= {m["pane"] for m in members}
    members.sort(key=lambda m: (ORDER[m["status"]], m["session"], int(m["window"] or 0)))
    return {"at": now, "members": members, "screens": screens, "unseen": sorted(unseen)}


def snapshot(now: float | None = None, max_age: float = CACHE_SECONDS) -> dict:
    """Shared snapshot: one process refreshes it under a lock, the rest reuse the file."""
    now = now or time.time()
    path = cache_directory() / "party.json"

    def stored() -> dict:
        try:
            value = json.loads(path.read_text())
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    if (current := stored()) and now - current.get("at", 0) < max_age:
        return current
    with open(cache_directory() / "party.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return stored() or {"at": 0, "members": []}
        current = stored()
        if current and now - current.get("at", 0) < max_age:
            return current
        fresh = collect(current, now)
        fd, name = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(fd, "w") as handle:
            json.dump(fresh, handle)
        os.replace(name, path)
        return fresh


def main() -> None:
    json.dump(snapshot(), sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
