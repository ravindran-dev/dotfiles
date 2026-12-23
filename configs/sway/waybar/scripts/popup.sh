#!/bin/sh
# Open or close a Dmon popup.
#   popup.sh <wifi|bluetooth|volume|calendar|hotspot|...> [args]
# Open already -> close it. Otherwise tell the warm popup process to open it,
# starting that process first if it is not running (first boot, just updated).
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
name="$1"; shift
case "$name" in
  wifi|bluetooth|volume|calendar|hotspot|wallpaper|notifications|media|power|netspeed|hub|launcher|gpu|clipboard|profile|battery) ;;
  *) echo "usage: popup.sh wifi|bluetooth|volume|calendar|hotspot|wallpaper|notifications|media|power|netspeed|hub|launcher|gpu|clipboard|profile|battery [args]" >&2; exit 2 ;;
esac

if [ "$name" = gpu ] && ! grep -qs '^0x10de$' /sys/bus/pci/devices/*/vendor; then
  exec notify-send -a "Dmon" -t 2500 "No NVIDIA GPU" "This computer uses its built-in graphics; there is nothing to control."
fi

pid="$(cat "$R/$name-popup.pid" 2>/dev/null)"
if { [ "$name" != hub ] || [ "$#" -eq 0 ]; } &&
   [ -n "$pid" ] && grep -qa "${name}_popup" "/proc/$pid/cmdline" 2>/dev/null; then
  exec kill -USR1 "$pid"                      # second click closes it
fi

fifo="$R/graphite-${name}_popup.fifo"
show() { [ -p "$fifo" ] && printf 'show %s\n' "$*" | dd of="$fifo" oflag=nonblock status=none 2>/dev/null; }
show "$@" && exit 0
setsid -f "${XDG_CONFIG_HOME:-$HOME/.config}/sway/popups-serve.sh" >/dev/null 2>&1
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  sleep 0.1
  show "$@" && exit 0
done
notify-send -a Dmon "The $name popup did not start" "Run install-dmon.sh to repair Dmon."
exit 1
