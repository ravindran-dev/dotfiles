#!/bin/sh
# before-sleep.sh and lid-close.sh tell Sway the displays are off.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
exec 9>"$R/graphite-resume-${WAYLAND_DISPLAY##*/}.lock"
flock -n 9 || exit 0

swaymsg 'output * power on'

# Restore whatever brightness was active before sleep - some panels reset to a
# low default across resume.
timeout 1s "$S/brightness.sh" restore >/dev/null 2>&1

# Repaint after Wayland has reconfigured the background layer. The second
# request covers outputs that complete their modeset after the first repaint.
(
  sleep 0.25
  timeout 6s "$S/dmon-run.sh" wallpaper redraw
  sleep 0.75
  timeout 6s "$S/dmon-run.sh" wallpaper redraw
) >"$R/graphite-resume-wallpaper.log" 2>&1 &
