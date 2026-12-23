#!/usr/bin/env bash
# Remove the AI Usage Monitor (keeps nothing running; config/state optional).
set -uo pipefail
DEST="${AI_USAGE_HOME:-$HOME/.local/share/ai-usage}"
systemctl --user disable --now ai-usage.service 2>/dev/null
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ai-usage.service"
systemctl --user daemon-reload
rm -rf "$DEST" "$HOME/.local/bin/ai-usage-popup" "$HOME/.local/bin/ai-usage-refresh" \
       "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/ai-usage"
if [[ ${1:-} == --purge ]]; then
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/ai-usage" "${XDG_STATE_HOME:-$HOME/.local/state}/ai-usage"
  echo "removed, including settings and notification state"
else
  echo "removed (settings kept in ~/.config/ai-usage - use --purge to delete them)"
fi
echo "remember to remove \"custom/ai-usage\" from your waybar config"
