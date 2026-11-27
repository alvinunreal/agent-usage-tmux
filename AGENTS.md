# Agents

## Instructions for all agents

When working in this repo, document any major concepts you introduce or discover in this file under the relevant section.

---

## Fork provider integration

- `scripts/usage_data.py` owns read-only provider collection, normalized quota windows, and the shared two-minute cache. Error snapshots expire after 30 seconds.
- `scripts/agent_usage.sh` supports macOS Bash 3.2 and renders Claude, Codex, Copilot, OpenCode Go, Antigravity, and Grok. It must not convert failed fetches into zero-percent bars.
- `scripts/usage_stats.py` uses the same cache for the dashboard. `scripts/usage_popup.sh` starts `usage_pager.py`, which forwards keys through a PTY to `less -RK` and distinguishes standalone Escape from arrow/page sequences. Escape and q close only this popup; global less bindings remain unchanged.
- `references/CodexBar` is a pinned API/authentication reference, not a runtime dependency. The upstream remote remains `artischocki/agent-usage-tmux`.
- Agent party board (inspired by the `references/party-hud` clone, not a dependency): `scripts/party_data.py` finds agents (claude, codex, copilot, opencode, agy, grok) by walking each pane's process tree, derives working/waiting/idle/done from capture-pane (CRC32 change within 4s, blocking-prompt regex on the last 15 lines; done = stopped while its window was hidden, cleared when seen), and shares one snapshot in `party.json` under an `fcntl` lock with a 2s TTL. It is read-only and never reads agent transcripts yet.
- `scripts/party_board.py` is the live popup (j/k, Enter jumps to the pane, q closes). It is opt-in via `set -g @agent_party_key <key>`, which `agent-usage.tmux` binds to a `display-popup`. `scripts/party_sidebar.py` keeps a 34-column sidebar pane (`party_board.py --sidebar`, marked `@agent_party_sidebar_pane`) in every window while `@agent_party_sidebar on`; hooks at index 1901 run `ensure`, which also closes windows left with only helper panes. `scripts/hud.py toggle`, bound by `@agent_hud_key`, flips `@agent_usage_top` and `@agent_party_sidebar` together so the strip and the sidebar appear and disappear as one HUD; both start off. `scripts/party_sidebar.py` is the main display (a window can hold several agent panes, which a status row cannot show). `scripts/party_line.py` is an alternative, opt-in (`@agent_party_line on`) status display: with `@agent_party_line on` it appends a centred `#()` segment to tmux's default `status-format[0]`, so tabs stay left and stats right on the one status line; turning it off unsets the format. It refreshes on `status-interval`. The row cannot be focused. The sidebar is a normal pane; tmux cannot make a pane unselectable and a focus-bounce hook was rejected as hacky. Pane border titles were rejected because they would cover the 1–2 row top usage strip pane. Planned next: context left per session, bells for hidden windows.
- Claude usage comes from the read-only OAuth usage endpoint. Never send model requests to poll quota.
- Copilot exposes monthly premium quotas and AI credits. Never invent an allowance for unlimited or token-only snapshots.
- OpenCode Go credentials are read from the active CLI SQLite credential table. Never fall back to legacy credentials after a v2 logout or refresh tokens automatically.
- Antigravity uses the structured `agy` usage command after checking version 1.1.11+. Keep auto-updates and browser launchers disabled, bound output and runtime, and stop the owned process group.
- Antigravity includes Gemini model groups only, in both the popup and status row. Show the lowest remaining Gemini quota for a status window; never average allowances or infer missing windows.
- Grok uses subscriber OAuth credentials and the CLI-proxy credits endpoint. A period without a usage percentage is unknown, not unused. Prepaid balances are cents on the wire.
- `@agent_usage_top on` uses `scripts/usage_top.py` to maintain a one-line top pane while leaving normal status options untouched. Hook index 1900 owns pane creation, layout repair, and focus redirection; disabling the option removes only marked usage panes. With the sidebar on, the strip spans the full window width above it and repeated `ensure` runs keep that layout stable.
- Minimal strip labels are Claude, Codex, Copilot, OpenCode, Gemini, and Grok. Omit a leading title, icons, and window-letter prefixes; show `--` for unknown usage and include each provider's reported reset countdown.
- Usage popup bindings use explicit black background and blue border styles, with lowercase prefix `u`.
- Keep progress bars in the details popup while leaving the top usage strip text-only.
- The recommended top-strip configuration selects weekly quotas for Claude, Codex, and Antigravity. Keep OpenCode Go and Copilot monthly, and Grok on its reported credit period.
- Codex popup reset credits come from the read-only account-scoped `wham/rate-limit-reset-credits` endpoint. Count only available, unexpired credits, recheck expiry when rendering, and keep inventory failures separate from quota failures. Never redeem resets.
- Claude popup reset credits ("Reset for free" in Claude Settings > Usage) come from the `cedar_ember` block of the OAuth usage response, requested with `?cedar_ember=1` and a `claude-cli/<version> (external, cli)` User-Agent. A 400, or a 403 without `user:profile`, retries once without the query. Count `resets_left` only for eligible, unpaused, started, unexpired grants; never read grant ids or redeem resets. A grant whose `clears` list lacks `seven_day` is model-scoped (Fable launch resets clear `five_hour` and `seven_day_overage_included`, the Fable weekly limit), so the popup groups resets as "All limits" or "<model> only".
- Claude HTTP 429 records the server's Retry-After (at least 60 seconds) as `retry_at` in the cache. No fetch happens before then, even on a manual refresh. The last good reading stays visible for up to three hours, dated by `read_at`.
- The details popup reads cached snapshots only (`stored_usage`) and never fetches. The top strip and status widgets keep the cache fresh.
- Claude credentials: on macOS the live token is in the Keychain item `Claude Code-credentials`; `~/.claude/.credentials.json` can be stale. Use whichever has the later `expiresAt`, and never refresh tokens.
- Run `python3 -m unittest discover -s tests -v` and `shellcheck agent-usage.tmux scripts/agent_usage.sh scripts/usage_menu.sh scripts/usage_popup.sh` after changes.

---

## Frontend

**Branch:** `frontend` (worktree at `.claude/worktrees/frontend`)
**Scope:** tmux status bar rendering - visual output only, no data fetching.

### What it owns

- `agent-usage.tmux` - plugin entrypoint. Replaces `#{claude_usage}`, `#{codex_usage}`, and `#{agent_usage}` in `status-right`/`status-left` with `#(scripts/agent_usage.sh <agent>)` calls.
- `agent-usage.tmux` also raises `status-right-length` / `status-left-length` when a usage placeholder is present, so adjacent text like the clock does not get clipped.
- `scripts/agent_usage.sh` - renders the progress bar. Accepts `claude`, `codex`, or no argument (renders both side by side).

### How the bar works

- tqdm-style: `✻ 42% ████▍      03:02` - `█` for filled, spaces for empty, with a dim background on the unfilled portion
- Sub-character precision using `▏▎▍▌▋▊▉` (1/8-cell steps via awk float math)
- Claude: orange (`colour214`), icon `✻`
- Codex: soft light gray (`colour250`), icon `>_`

### Data source interface

The script reads a tmux option per agent:
- `@agent_usage_cmd_claude` - shell command that prints 0-100
- `@agent_usage_cmd_codex` - shell command that prints 0-100
- `@agent_usage_reset_cmd_claude` - shell command that prints seconds until reset
- `@agent_usage_reset_cmd_codex` - shell command that prints seconds until reset
- `@agent_usage_show_icons` - `on|off`, controls whether the combined multi-agent bar shows the leading agent icons
- Falls back to `@agent_usage_cmd` (legacy) for claude if the above is unset
- Falls back to `@agent_usage_reset_cmd` (legacy) for claude if the above is unset
- Falls back to `@agent_usage_disable_icons` (legacy inverse toggle) if `@agent_usage_show_icons` is unset

The frontend does **not** implement data fetching. Leave `scripts/fetch_*.py` and `scripts/claude_usage.sh` to the backend agent.

### Local dev

The TPM plugin dir is symlinked to the repo root:
```
~/.config/tmux/plugins/agent-usage-tmux -> ~/code/agent-usage-tmux
```
Changes are live after: `tmux source ~/.config/tmux/tmux.conf`

## Backend

The backend consists of two Python scripts that fetch rate-limit utilisation from their respective APIs and print a single integer (0-100) representing **remaining** usage to stdout. These are consumed by the tmux bar script (`scripts/claude_usage.sh`).

### `scripts/fetch_claude_usage.py`

**Auth:** Reads the Claude Code OAuth token from `~/.claude/.credentials.json` (`claudeAiOauth.accessToken`). This file is written by `claude` on login and uses the `oauth-2025-04-20` beta header.

**How usage is fetched:** There is no dedicated usage endpoint. Instead, the script makes a minimal POST to `api.anthropic.com/v1/messages` (1 token, cheapest model: `claude-haiku-4-5-20251001`) and reads the rate-limit headers from the HTTP response:

- `anthropic-ratelimit-unified-5h-utilization` - fraction used of the 5-hour rolling window
- `anthropic-ratelimit-unified-7d-utilization` - fraction used of the 7-day rolling window
- `anthropic-ratelimit-unified-representative-claim` - which window is currently the binding constraint (`five_hour` or `seven_day`)

In `auto` mode (default), the script uses the representative claim to pick the right window. The fraction is subtracted from 1 and multiplied by 100 to get remaining percentage.

**Options:** `--window 5h|7d|auto`, `--field percent|reset_at|reset_in`, `--raw` (print all rate-limit headers), `--timeout`, `--credentials-file`

### `scripts/fetch_codex_usage.py`

**Auth:** Reads `~/.codex/auth.json` (`tokens.access_token` + `tokens.account_id`). The account ID is sent as a `ChatGPT-Account-Id` header alongside the Bearer token.

**How usage is fetched:** Hits a dedicated endpoint - `https://chatgpt.com/backend-api/wham/usage` - which returns a JSON body with `rate_limit.primary_window.used_percent` (5-hour window) and `rate_limit.secondary_window.used_percent` (7-day window). The `used_percent` value is subtracted from 100 to get remaining percentage.

**Options:** `--window primary|secondary`, `--field percent|reset_at|reset_in`, `--raw` (print full JSON), `--timeout`, `--proxy-url`, `--auth-file`

### Tmux integration

`scripts/claude_usage.sh` calls `fetch_claude_usage.py` by default. The data source can be overridden by setting `@claude_usage_cmd` in `tmux.conf`:

```
set -g @claude_usage_cmd "python3 /path/to/scripts/fetch_codex_usage.py"
```

The plugin entrypoint is `agent-usage.tmux`, which replaces the `#{claude_usage}` placeholder in `status-right`/`status-left` with a call to `claude_usage.sh`.
