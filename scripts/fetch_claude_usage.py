#!/usr/bin/env python3
"""
Fetch Claude Code rate-limit utilisation from the read-only OAuth usage API.

Auth is read from ~/.claude/.credentials.json (claudeAiOauth.accessToken).
The utilisation percentage for the representative rate-limit window is
written to stdout as a plain integer (0-100).
"""

import argparse
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_CREDENTIALS_PATH = Path.home() / ".claude" / ".credentials.json"
DEFAULT_MESSAGES_URL = "https://api.anthropic.com/api/oauth/usage"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch Claude Code rate-limit utilisation percentage."
    )
    parser.add_argument(
        "--credentials-file",
        default=str(DEFAULT_CREDENTIALS_PATH),
        help=f"Path to Claude credentials JSON (default: {DEFAULT_CREDENTIALS_PATH})",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_MESSAGES_URL,
        help=f"Anthropic usage endpoint (default: {DEFAULT_MESSAGES_URL})",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="HTTP timeout in seconds (default: 15)",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print raw rate-limit header values instead of a single percentage.",
    )
    parser.add_argument(
        "--field",
        choices=["percent", "reset_at", "reset_in"],
        default="percent",
        help=(
            "Which value to print: remaining percentage, reset epoch time, "
            "or seconds until reset (default: percent)"
        ),
    )
    parser.add_argument(
        "--window",
        choices=["5h", "7d", "auto"],
        default="auto",
        help=(
            "Which rate-limit window to report: 5h, 7d, or auto (use the "
            "representative claim, default: auto)"
        ),
    )
    return parser.parse_args()


KEYCHAIN_SERVICE = "Claude Code-credentials"


def keychain_oauth() -> dict:
    """Claude Code on macOS keeps its live, auto-refreshed login in the Keychain."""
    if sys.platform != "darwin":
        return {}
    try:
        secret = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
            capture_output=True, text=True, timeout=5, check=True).stdout
        return json.loads(secret).get("claudeAiOauth") or {}
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, AttributeError):
        return {}


def load_credentials(credentials_path: Path) -> str:
    """Return the stored access token that expires last (Keychain or credentials file)."""
    candidates = [keychain_oauth()]
    try:
        candidates.append(json.loads(credentials_path.read_text()).get("claudeAiOauth") or {})
    except FileNotFoundError:
        pass
    except (json.JSONDecodeError, AttributeError) as exc:
        if not candidates[0].get("accessToken"):
            raise SystemExit(f"failed to parse credentials file {credentials_path}: {exc}")
    candidates = [oauth for oauth in candidates if oauth.get("accessToken")]
    if not candidates:
        raise SystemExit(f"no Claude login in the Keychain or {credentials_path}")
    best = max(candidates, key=lambda oauth: oauth.get("expiresAt") or 0)
    return best["accessToken"]


class RateLimited(SystemExit):
    """HTTP 429 from the usage endpoint, with the server's Retry-After when given."""

    def __init__(self, retry_after: float | None):
        super().__init__("HTTP 429: Claude usage endpoint is rate limited")
        self.retry_after = retry_after


def claude_version() -> str:
    try:
        output = subprocess.run(["claude", "--version"], capture_output=True, text=True,
                                timeout=5, check=True).stdout
        match = re.match(r"\s*(\d+\.\d+\.\d+)", output)
        if match:
            return match.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return "2.1.0"


def retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def fetch_payload(url: str, access_token: str, timeout: float) -> dict:
    """Read usage plus the saved limit-reset inventory (`cedar_ember`).

    The inventory query is optional: a 400, or a 403 that is not a missing-scope error,
    retries once without it so quota windows still load.
    """
    version = claude_version()
    attempts = (
        (f"{url}?cedar_ember=1", f"claude-cli/{version} (external, cli)"),
        (url, f"claude-code/{version}"),
    )
    for index, (target, agent) in enumerate(attempts):
        request = Request(
            target,
            headers={
                "Authorization": f"Bearer {access_token}",
                "anthropic-beta": "oauth-2025-04-20",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": agent,
            },
            method="GET",
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 429:
                raise RateLimited(retry_after_seconds(exc.headers.get("Retry-After")))
            body = exc.read().decode("utf-8", "replace") if exc.code == 403 else ""
            optional = exc.code == 400 or (exc.code == 403 and "user:profile" not in body)
            if index == 0 and optional:
                continue
            raise SystemExit(f"HTTP {exc.code}: check Claude login")
        except URLError as exc:
            raise SystemExit(f"request failed: {exc}")
    raise SystemExit("request failed")


def fetch_rate_limit_headers(
    url: str,
    access_token: str,
    timeout: float,
    payload: dict | None = None,
) -> dict:
    """Adapt read-only OAuth meters to the existing rate-limit header interface."""
    from datetime import datetime
    if payload is None:
        payload = fetch_payload(url, access_token, timeout)
    headers = {}
    for source, window in (("five_hour", "5h"), ("seven_day", "7d")):
        data = payload.get(source)
        if not isinstance(data, dict):
            continue
        prefix = f"anthropic-ratelimit-unified-{window}"
        headers[f"{prefix}-utilization"] = str(float(data["utilization"]) / 100)
        if data.get("resets_at"):
            headers[f"{prefix}-reset"] = str(int(datetime.fromisoformat(
                data["resets_at"].replace("Z", "+00:00")).timestamp()))
    return headers


def select_window(headers: dict, window: str) -> str:
    representative = headers.get(
        "anthropic-ratelimit-unified-representative-claim",
        "five_hour",
    )

    if window == "auto":
        return "5h" if representative == "five_hour" else "7d"
    return window


def parse_utilisation(headers: dict, window: str) -> tuple[int, int, dict]:
    raw = {
        k: v
        for k, v in headers.items()
        if k.startswith("anthropic-ratelimit-unified")
    }

    window_key = select_window(headers, window)

    util_key = f"anthropic-ratelimit-unified-{window_key}-utilization"
    util_str = headers.get(util_key)
    reset_key = f"anthropic-ratelimit-unified-{window_key}-reset"
    reset_str = headers.get(reset_key)

    if util_str is None:
        raise SystemExit(
            f"rate-limit utilisation header '{util_key}' not found in response"
        )
    if reset_str is None:
        raise SystemExit(
            f"rate-limit reset header '{reset_key}' not found in response"
        )

    try:
        util_float = float(util_str)
    except ValueError:
        raise SystemExit(f"could not parse utilisation value: {util_str!r}")
    try:
        reset_at = int(reset_str)
    except ValueError:
        raise SystemExit(f"could not parse reset value: {reset_str!r}")

    pct = max(0, min(100, 100 - round(util_float * 100)))
    return pct, reset_at, raw


def main() -> None:
    args = parse_args()
    credentials_path = Path(args.credentials_file).expanduser()

    access_token = load_credentials(credentials_path)
    headers = fetch_rate_limit_headers(args.url, access_token, args.timeout)
    pct, reset_at, raw = parse_utilisation(headers, args.window)

    if args.raw:
        for k, v in sorted(raw.items()):
            print(f"{k}: {v}")
        return

    if args.field == "percent":
        print(pct)
    elif args.field == "reset_at":
        print(reset_at)
    else:
        print(max(0, reset_at - int(time.time())))


if __name__ == "__main__":
    main()
