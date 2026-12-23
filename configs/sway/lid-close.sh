#!/bin/sh
# Keep the panel dark after the compositor acknowledges the session lock.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if "$S/autolock-enabled.sh"; then
  date +%s > "$R/graphite-lid-close-ts"
  "$S/lock.sh" --lock-only || exit 1
fi
"$S/brightness.sh" save 2>/dev/null || true
swaymsg 'output * power off'
