#!/bin/sh
# dmon-run.sh <command> [args...]
# Runs a command of the Dmon programs: windows live in dmon-popups, everything
# else in dmon-daemon.
case "${1:-}" in
  hotspot-toggle|launch-toast|screenshot-toast|volume-osd|brightness-osd|power-osd|file-progress|share-picker|format-wheel|serve|list)
    name=dmon-popups chosen=${DMON_POPUPS:-} ;;
  *) name=dmon-daemon chosen=${DMON_DAEMON:-} ;;
esac
for bin in "$chosen" "$HOME/.local/lib/dmon/$name" "/usr/lib/dmon/$name"; do
  [ -n "$bin" ] && [ -x "$bin" ] && exec "$bin" "$@"
done
echo "$name is not installed: run install-dmon.sh" >&2
exit 127
