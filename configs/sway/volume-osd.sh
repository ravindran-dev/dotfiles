#!/bin/sh
# Feeds "<volume> <muted 0|1>" into the volume OSD's FIFO - called after every
# volume/mute keybinding in sway/config, reading back what pactl settled on.
set -eu
OSD_SOCK="$XDG_RUNTIME_DIR/volume-osd.sock"
[ -p "$OSD_SOCK" ] || exit 0
mute=0
[ "$(pactl get-sink-mute @DEFAULT_SINK@ | awk '{print $2}')" = "yes" ] && mute=1
vol="$(pactl get-sink-volume @DEFAULT_SINK@ | awk -F'/' '/Volume:/{gsub(/[ %]/,"",$2); print $2; exit}')"
echo "${vol:-0} $mute" > "$OSD_SOCK"
