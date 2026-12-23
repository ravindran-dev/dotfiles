# AI Usage Monitor — Waybar

Your remaining **Claude Code**, **OpenAI Codex**, and **Google Antigravity** plan limits in Waybar as three individual logo buttons (`group/ai-usage`), each opening its own native layer-shell popup (activity rings, reset countdowns, tokens/session info) and low-usage notifications. Wayland-native: sway, Hyprland, other wlroots desktops.

- **Click** any logo (`Claude`, `Codex`, `Antigravity`): opens that provider's individual usage quota popup.
- **Right-click**: refresh now.

The bar shows each provider's **most constrained** window (the one that stops
you first). `*` = the data is older than `stale_after_minutes`.

## Where the numbers come from (local only)

| | Claude Code | Codex |
|---|---|---|
| Plan limits | `~/.claude.json` → `cachedUsageUtilization` (the server's own utilization, cached by Claude Code: 5-hour + weekly, `resets_at`, `fetchedAtMs`) | `~/.codex/sessions/**/rollout-*.jsonl` → `token_count` events → `rate_limits.primary/secondary` (`used_percent`, `window_minutes`, `resets_at`) |
| Freshness | live (3 min) - or Claude Code's last fetch | as of the last Codex turn |
| Tokens today | `~/.claude/projects/*/*.jsonl` `message.usage`, deduplicated by message id | `last_token_usage` of today's `token_count` events |

* **Live Claude data (opt-in, on by default here).** Claude Code refreshes its
  cache only every ~1-2 h, so with `"claude_live": true` the daemon asks
  Anthropic directly - the same `GET api.anthropic.com/api/oauth/usage` that
  Claude Code makes - every 3 min while a Claude session or the popup is active
  (10 min when idle, never more than once per 2 min). If Anthropic answers
  429 (too many requests) it pauses as long as asked, or 5 -> 10 -> 20 -> 30
  min, and the card says when it resumes. It uses the OAuth token Claude Code already keeps in
  `~/.claude/.credentials.json`: read into memory per request, never copied,
  stored, logged or refreshed. Nothing else is sent. The card says `live ·` or
  `cached ·`. Turn it off in the popup's settings to go fully local.
* **Codex stays fully local**; `auth.json` is never read. Nothing is uploaded.
* **Nothing is invented.** Percentages come only from the providers' own data.
  Window names come from the real window length: a free Codex plan has one
  **30-day** window, not 5-hour/weekly. Token counts are never turned into
  percentages.
* **Unknown ≠ zero.** If a window's reset time has passed and no newer data has
  arrived, it shows "reset — waiting for new data" instead of a guess.
* **Codex hides itself** when Codex isn't installed, has no limit data, or
  hasn't been used for 30 days.

## Install

```sh
scripts/install.sh
```

No root. It installs to `~/.local/share/ai-usage`, puts `ai-usage-popup` and
`ai-usage-refresh` in `~/.local/bin`, and enables the user service
`ai-usage.service` (starts at login, `default.target`). Then add the Waybar
module and CSS that the installer prints (also in `waybar/`), and reload Waybar.

It needs the Dmon programs (`../install-dmon.sh` builds them) and, on Arch,
`gtk3 gtk-layer-shell libnotify curl waybar`.

Optional instant popup (pre-started, GTK already loaded):

* **Dmon:** nothing to do, the process behind the other popups serves this one too
* **sway without Dmon:** `exec ~/.local/bin/ai-usage-popup --serve`
* **Hyprland:** see `waybar/hyprland.conf` (`exec-once` + `layerrule = noanim`)

## Use

* **Click** the module: details popup, placed under the module.
* **Right-click**: refresh now.
* In the popup: **R** refresh · **P** pin (keep open when clicking outside) ·
  **S** settings (show/hide Claude or Codex, notifications, open
  `~/.claude`, `~/.codex`, `config.json`) · **Esc** close.

## Notifications

`notify-send` at **20 %** (normal urgency) and **5 %** (critical) remaining,
separately per provider and per window; each fires once per reset period
(state in `~/.local/state/ai-usage/notified.json`).

## Settings — `~/.config/ai-usage/config.json`

```json
{ "show_claude": true, "show_codex": true, "warn_percent": 20,
  "critical_percent": 5, "notifications": true,
  "stale_after_minutes": 180, "tick_seconds": 10,
  "claude_live": true, "live_interval_seconds": 180, "idle_interval_seconds": 600 }
```

## How it works

```
Claude Code   ~/.claude.json + session logs ─┐
Codex         ~/.codex/sessions              ├─ dmon-daemon ai-usage daemon   (Gio file monitors + 10 s tick)
Antigravity   ~/.gemini/antigravity-cli      ┘    │  writes $XDG_RUNTIME_DIR/ai-usage/state.json
dmon-daemon ai-usage bar   module JSON ◀── SIGRTMIN+9 ─┤  (only when the bar text changes)
dmon-popups                GTK3 layer-shell, watches state.json, live rings + countdowns
```

The sources are `rust/dmon-daemon/src/aiusage/` and `rust/dmon-popups/src/aiusage.rs`.

* One daemon (flock), event-driven; the 10 s tick only re-evaluates
  countdowns/staleness and re-attaches watches for new session folders.
* Large Codex logs are read from the end (limits) and by byte offset (tokens),
  never re-scanned.

## Uninstall

```sh
scripts/uninstall.sh            # keep settings
scripts/uninstall.sh --purge    # also remove settings + notification state
```
