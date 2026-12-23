#!/bin/sh
# Use an idle timer scoped to one confirmed lock, independent of session idle time.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
display_sleep="$R/dmon-display-sleep-${WAYLAND_DISPLAY##*/}.lock"
umask 077
if [ "${1:-}" = idle-wake ]; then
  flock -n "$display_sleep" swaymsg 'output * power on' >/dev/null
  exit 0
fi
pid="${2:-}"
case "$pid" in ''|*[!0-9]*) exit 2 ;; esac
state="$R/graphite-lock-power-${WAYLAND_DISPLAY##*/}"
blanked="$state.$pid.off"

still_locked() {
  "$S/lock.sh" --ready "$pid"
}

on_battery() {
  [ "$(busctl --system --timeout=1s get-property org.freedesktop.UPower \
    /org/freedesktop/UPower org.freedesktop.UPower OnBattery 2>/dev/null)" = 'b true' ]
}

wake_display() {
  if [ -f "$blanked" ]; then
    rm -f "$blanked"
    "$0" idle-wake
  fi
}

case "${1:-}" in
  blank)
    if on_battery && still_locked && flock -n "$display_sleep" swaymsg 'output * power off' >/dev/null; then
      : > "$blanked"
    fi ;;
  wake) wake_display ;;
  suspend)
    if on_battery && still_locked; then
      flock -n "$display_sleep" systemctl suspend
    fi ;;
  watch)
    on_battery && still_locked && flock -n "$display_sleep" true || exit 0
    exec 8>"$state.lock"
    flock -w 2 8 && still_locked || exit 0
    export DMON_LOCK_POWER="$S/lock-power.sh" DMON_LOCK_PID="$pid"
    swayidle -w \
      timeout 4 '"$DMON_LOCK_POWER" blank "$DMON_LOCK_PID"' \
        resume '"$DMON_LOCK_POWER" wake "$DMON_LOCK_PID"' \
      timeout 20 '"$DMON_LOCK_POWER" suspend "$DMON_LOCK_PID"' 8>&- &
    watcher=$!
    cleanup() {
      kill "$watcher" 2>/dev/null || :
      wait "$watcher" 2>/dev/null || :
      wake_display
    }
    trap cleanup EXIT
    trap 'exit 0' HUP INT TERM
    while kill -0 "$watcher" 2>/dev/null && still_locked && on_battery; do
      sleep 2
    done ;;
  *) exit 2 ;;
esac
