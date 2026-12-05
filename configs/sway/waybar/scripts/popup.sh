#!/bin/sh
# Open/close a GRAPHITE bar popup FAST.
#   popup.sh <wifi|bluetooth|volume|calendar|hotspot> [args]
# Open already -> close it (toggle). Otherwise wake the warm (pre-imported)
# popup through its FIFO - no Python/GTK start-up on the click path. If no warm
# popup is listening (first boot, just updated), fall back to a cold launch.
W="$HOME/.config/sway/waybar"
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
name="$1"; shift
case "$name" in
  wifi|bluetooth|volume|calendar|hotspot|wallpaper|notifications|media|power|netspeed) script="$W/$name-popup/${name}_popup.py" ;;
  *) echo "usage: popup.sh wifi|bluetooth|volume|calendar|hotspot|wallpaper|notifications|media|power|netspeed [args]" >&2; exit 2 ;;
esac

pid="$(cat "$R/$name-popup.pid" 2>/dev/null)"
if [ -n "$pid" ] && grep -qa "${name}_popup" "/proc/$pid/cmdline" 2>/dev/null; then
  exec kill -USR1 "$pid"                      # second click closes it
fi

fifo="$R/graphite-${name}_popup.fifo"
if [ -p "$fifo" ] && printf 'show %s\n' "$*" | dd of="$fifo" oflag=nonblock status=none 2>/dev/null; then
  exit 0                                      # warm popup is building now
fi
exec python3 "$script" "$@"                   # cold fallback
