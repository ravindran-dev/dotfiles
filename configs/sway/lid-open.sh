#!/bin/sh
# Confirm the lock before bringing the display back after a lid close.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -f "$R/graphite-lid-close-ts" ]; then
  if "$S/autolock-enabled.sh"; then
    "$S/lock.sh" --lock-only || exit 1
  fi
  rm -f "$R/graphite-lid-close-ts"
fi
exec "$S/resume-fix.sh"
