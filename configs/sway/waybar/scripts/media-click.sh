#!/bin/sh
# Single-click on Waybar media waves -> toggle Dynamic Island media popup.
# Double-click (within 250ms)      -> focus the active music player window.
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
PENDING="$R/waybar-media-click.pending"
W="$HOME/.config/sway/waybar"

if [ -f "$PENDING" ]; then
  rm -f "$PENDING"
  pid="$(cat "$R/media-popup.pid" 2>/dev/null)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill -USR1 "$pid" 2>/dev/null || true
  fi
  exec sh "$W/scripts/media-focus-window.sh"
fi

touch "$PENDING"
(
  sleep 0.25
  if [ -f "$PENDING" ]; then
    rm -f "$PENDING"
    exec "$W/scripts/popup.sh" media
  fi
) >/dev/null 2>&1 &
