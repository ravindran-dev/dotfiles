#!/bin/sh
# Start the warm process behind every bar popup; popup.sh talks to it.
run="${XDG_CONFIG_HOME:-$HOME/.config}/sway/dmon-run.sh"
names=
for p in $("$run" list); do
  [ "$p" = gpu ] && ! grep -qs '^0x10de$' /sys/bus/pci/devices/*/vendor && continue
  names="$names ${p}_popup"
done
[ -n "$names" ] || exit 1
# shellcheck disable=SC2086  # one argument per popup name
exec "$run" serve $names
