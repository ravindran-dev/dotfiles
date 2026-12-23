#!/bin/sh
# GRAPHITE idle / power plan (when autolock is enabled):
#   4:30  dim the panel to 25%           (any input restores it immediately)
#   5:00  lock screen and turn panel off (any input wakes panel)
#   any time locked: panel off after 30 s without input
# When autolock is disabled, idle dimming and idle power-off are skipped so
# the display stays awake.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
L="$S/lock.sh"
B="$S/brightness.sh"

export DMON_SWAY_DIR="$S" DMON_LOCK="$L" DMON_BRIGHTNESS="$B"

set --
if "$S/autolock-enabled.sh"; then
  set -- timeout 270 '"$DMON_BRIGHTNESS" dim' resume '"$DMON_BRIGHTNESS" undim' \
    timeout 300 '"$DMON_LOCK" && swaymsg "output * power off"' resume '"$DMON_SWAY_DIR/lock-power.sh" idle-wake'
fi

exec swayidle -w "$@" \
  timeout 30 '"$DMON_LOCK" --ready && swaymsg "output * power off"' resume '"$DMON_SWAY_DIR/lock-power.sh" idle-wake' \
  before-sleep '"$DMON_SWAY_DIR/before-sleep.sh"' \
  after-resume '"$DMON_SWAY_DIR/resume-fix.sh"' \
  lock '"$DMON_LOCK"'
