#!/usr/bin/env python3
"""Detailed, cached usage dashboard for tmux popups."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import sys
import time

sys.dont_write_bytecode = True
from usage_data import LABELS, PROVIDERS, WINDOWS, cached_usage, stored_usage

# Older than this, the strip is not keeping the cache warm (it is off or hidden),
# so the popup fetches instead of showing a reading that may be days old.
STALE_AFTER = 600

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
ACCENT = "\033[38;5;117m"
ORANGE = "\033[38;5;214m"
RED = "\033[38;5;160m"
BAR_WIDTH = 16


def colour_for(remaining: int) -> str:
    return RED if remaining <= 20 else ORANGE if remaining <= 50 else ACCENT


def bar(remaining: int) -> str:
    filled = round(max(0, min(100, remaining)) * BAR_WIDTH / 100)
    return (f"{colour_for(remaining)}{'█' * filled}"
            f"{DIM}{'░' * (BAR_WIDTH - filled)}{RESET}")


def fmt_delta(seconds: int) -> str:
    if seconds <= 0:
        return "now"
    days, rest = divmod(max(0, seconds), 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f"{days}d{hours}h"
    if hours and minutes:
        return f"{hours}h{minutes}m"
    if hours:
        return f"{hours}h"
    return f"{minutes}m" if minutes else "<1m"


def reset_credits_page(data: dict) -> None:
    if data.get("reset_credits_error"):
        print(f"  {ORANGE}Usage resets unavailable: {data['reset_credits_error']}{RESET}")
    elif "reset_credits" in data:
        now = int(time.time())
        credits = [
            credit for credit in data["reset_credits"]
            if credit["expires_at"] is None or credit["expires_at"] > now
        ]
        print(f"  {BOLD}Usage resets{RESET}  {len(credits)} available")
        if any("scope" in credit for credit in credits):
            groups = {}
            for credit in credits:
                key = (credit.get("scope", "All limits"), credit["expires_at"])
                groups[key] = groups.get(key, 0) + 1
            for (scope, expiry), count in groups.items():
                if expiry is None:
                    description = "expiry not reported"
                else:
                    date = datetime.fromtimestamp(expiry)
                    description = f"expires {date:%b %d %Y, %H:%M}  ({fmt_delta(expiry - now)} left)"
                print(f"    {DIM}{count}× {scope:<14} {description}{RESET}")
            return
        for index, credit in enumerate(credits, 1):
            expiry = credit["expires_at"]
            if expiry is None:
                description = "expiry not reported"
            else:
                date = datetime.fromtimestamp(expiry)
                description = f"expires {date:%b %d %Y, %H:%M}  ({fmt_delta(expiry - now)} left)"
            print(f"    {DIM}Reset {index}  {description}{RESET}")


def provider_page(provider: str, data: dict) -> None:
    print(f"\n{BOLD}{LABELS[provider]}{RESET}", flush=True)
    if data.get("error"):
        print(f"  {RED}{data['error']}{RESET}")
        return
    if data.get("stale_error"):
        age = fmt_delta(int(time.time() - data.get("read_at", data.get("fetched_at", 0))))
        print(f"  {ORANGE}Showing reading from {age} ago ({data['stale_error']}){RESET}")
    selected_windows = data.get("details") or [
        data["windows"][window] for window in WINDOWS[provider] if window in data["windows"]
    ]
    for selected in [*selected_windows, *data.get("scoped", [])]:
        pct = selected["remaining"]
        reset_at = selected["reset_at"]
        reset = "--"
        if reset_at is not None:
            date = datetime.fromtimestamp(reset_at)
            delta = fmt_delta(reset_at - int(time.time()))
            reset = f"{delta:<8} {date:%b %d %H:%M}"
        print(f"  {selected['label']:<32} {colour_for(pct)}{BOLD}{pct:3d}%{RESET}"
              f"  {bar(pct)}    {DIM}{reset}{RESET}")
    if data.get("extra_usage"):
        extra = data["extra_usage"]
        print(f"  {BOLD}Extra usage{RESET}  {extra['used']:,.2f} / {extra['limit']:,.2f} "
              f"{extra['currency']} spent this month")
    if provider == "codex" and data.get("credit_balance") is not None:
        print(f"  {BOLD}Credits left{RESET}  {data['credit_balance']:,.0f}")
    if provider in ("claude", "codex"):
        reset_credits_page(data)
    if data.get("credits_used") is not None:
        print(f"  {DIM}{data['credits_used']:,.0f} AI credits used this month{RESET}")
    elif not data["windows"]:
        print(f"  {data.get('status', 'No metered quota reported')}")
    if data.get("balance_usd") is not None:
        print(f"  {DIM}${data['balance_usd']:.2f} prepaid balance{RESET}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", nargs="?", choices=(*PROVIDERS, "all"), default="all")
    parser.add_argument("--nonce", default="0")
    args = parser.parse_args()
    providers = PROVIDERS if args.provider == "all" else (args.provider,)
    print(f"{BOLD}AGENT USAGE{RESET}  {DIM}Account quotas · remaining allowance{RESET}", flush=True)
    print(f"\n  {DIM}{'Window':<32} {'Left':>4}  {'':<{BAR_WIDTH}}    Resets in{RESET}")
    readings = {provider: stored_usage(provider) for provider in providers}
    stale = [p for p, d in readings.items() if time.time() - d.get("fetched_at", 0) > STALE_AFTER]
    if stale:
        # cached_usage keeps the shared lock, TTLs and Retry-After, so this cannot hammer providers.
        with ThreadPoolExecutor(len(stale)) as pool:
            readings.update(zip(stale, pool.map(lambda p: cached_usage(p, args.nonce), stale)))
    ages = []
    for provider in providers:
        data = readings[provider]
        provider_page(provider, data)
        ages.append(time.time() - data.get("fetched_at", time.time()))
    oldest = int(max(ages, default=0))
    age = "just now" if oldest < 60 else f"{fmt_delta(oldest)} ago"
    print(f"\n{DIM}Cached readings, oldest {age} · arrows scroll · Esc / q closes{RESET}")


if __name__ == "__main__":
    main()
