#!/usr/bin/env bash
# Dmon shortcuts (Super+H): every binding in this user's sway config, described
# in plain words, searchable; Enter copies the keys.
set -euo pipefail

config="${XDG_CONFIG_HOME:-$HOME/.config}/sway/config"
here="$(dirname "$(readlink -f "$0")")"

if [[ ! -r "$config" ]]; then
  notify-send -a "Dmon" "Shortcuts" "Cannot read $config"
  exit 1
fi

list="$("$here/dmon-run.sh" keybindings "$config")"

chosen="$(printf '%s\n' "$list" | wofi --dmenu -i -p "Search Dmon shortcuts" \
  --width 820 --lines 12 --location center \
  --style "$HOME/.config/wofi/style.css" || true)"

[[ -n "$chosen" ]] || exit 0

# the first column (24 chars) is the key combination
key="$(printf '%s' "${chosen:0:24}" | sed 's/[[:space:]]*$//')"
printf '%s' "$key" | wl-copy
notify-send -a "Dmon" -t 2000 "Shortcut copied" "$key"
