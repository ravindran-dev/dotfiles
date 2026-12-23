#!/bin/sh
# Secure the session (when autolock is on) before any potentially slow disk or brightness operation.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
if "$S/autolock-enabled.sh"; then
  "$S/lock.sh" --lock-only || exit 1
fi
"$S/brightness.sh" save 2>/dev/null || true
# Transition to off before suspend so wake only needs one power-on request.
timeout 1s swaymsg 'output * power off' >/dev/null 2>&1 || true
