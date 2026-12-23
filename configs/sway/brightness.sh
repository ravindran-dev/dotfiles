#!/bin/sh
# brightness.sh dim|undim|save|restore|show
#   dim/undim     idle dimming (never raises an already darker panel)
#   save/restore  around sleep and lid close
#   show          send the panel's current level to the brightness slider
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
DIM="$R/graphite-brightness-before-dim"
SLEEP="$R/graphite-brightness-before-sleep"
case "${1:-}" in
  dim)
    cur="$(brightnessctl get)" max="$(brightnessctl max)"
    if [ "$cur" -gt $((max / 4)) ]; then
      echo "$cur" > "$DIM"
      brightnessctl -q set 25%
    fi ;;
  undim)
    [ -f "$DIM" ] && brightnessctl -q set "$(cat "$DIM")"
    rm -f "$DIM" ;;
  save)
    # while dimmed, the value to come back to is the pre-dim one
    if [ -f "$DIM" ]; then cat "$DIM" > "$SLEEP"; else brightnessctl get > "$SLEEP"; fi ;;
  restore)
    [ -f "$SLEEP" ] && brightnessctl -q set "$(cat "$SLEEP")" ;;
  show)
    fifo="$R/brightness-osd.sock"
    [ -p "$fifo" ] || exit 0
    level="$(brightnessctl -c backlight -m info | awk -F, 'NR == 1 { sub(/%$/, "", $4); print $4 }')"
    if [ -n "$level" ]; then
      printf '%s\n' "$level" | dd of="$fifo" oflag=nonblock status=none 2>/dev/null || :
    fi ;;
  *) echo "usage: brightness.sh dim|undim|save|restore|show" >&2; exit 2 ;;
esac
