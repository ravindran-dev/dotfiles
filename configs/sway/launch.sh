#!/bin/sh
# launch.sh NAME ICON MATCH cmd args...  - show the Dmon Launch toast, then run the app.
name=$1 icon=$2 match=$3
shift 3
# Sway can start before the login shell adds per-user executables to PATH.
if ! command -v "$1" >/dev/null 2>&1; then
  PATH="$HOME/.local/bin:$PATH"
  export PATH
  if ! command -v "$1" >/dev/null 2>&1; then
    printf 'Dmon could not find %s\n' "$1" >&2
    exit 127
  fi
fi
run="${XDG_CONFIG_HOME:-$HOME/.config}/sway/dmon-run.sh"
before_ids=""
if command -v swaymsg >/dev/null 2>&1 && command -v jq >/dev/null 2>&1; then
  before_ids="$(swaymsg -t get_tree 2>/dev/null | jq -r '[.. | objects | select(.type=="con" or .type=="floating_con") | .id] | join(",")' 2>/dev/null || true)"
fi
setsid -f "$run" launch-toast --icon "$icon" --match "$match" --before-ids "$before_ids" -- "$name" >/dev/null 2>&1
exec "$@"
