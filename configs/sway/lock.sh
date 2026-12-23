#!/bin/sh
# Dmon Lock. Return after the compositor confirms a secure session lock.
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
state="$R/graphite-lock-${WAYLAND_DISPLAY##*/}"
log="$R/graphite-lock.log"
umask 077

locker_alive() {
  [ -r "$state.pid" ] && read -r pid backend < "$state.pid" || return 1
  case "$backend" in quickshell|hyprlock|swaylock) ;; *) return 1 ;; esac
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  [ "$(cat "/proc/$pid/comm" 2>/dev/null)" = "$backend" ]
}

lock_ready() {
  locker_alive || return 1
  case "$backend" in
    quickshell) grep -aq 'DMON_LOCK secure' "$log" ;;
    hyprlock) grep -q 'onLockLocked called' "$log" ;;
    swaylock) [ -s "$state.ready" ] ;;
  esac
}

case "${1:-}" in
  --sleep) exec "$config/sway/dmon-run.sh" session-sleep ;;
  --ready)
    lock_ready && { [ "$#" -eq 1 ] || [ "$pid" = "$2" ]; }
    exit $? ;;
  ''|--lock-only) ;;
  *) exit 2 ;;
esac

exec 9>"$state.lock"
flock -w 4 9 || exit 1

gdbus call --session --timeout 1 --dest org.dmon.Jarvis --object-path /org/dmon/Jarvis \
  --method org.freedesktop.Application.ActivateAction close '[]' '{}' >/dev/null 2>&1 9>&- &

if ! locker_alive; then
  : > "$log"
  : > "$state.ready"
  (
    # A temporary compositor binding consumes wake-up Space before a locker
    # can append it to the password. Remove it as soon as the locker exits so
    # Space remains an ordinary key throughout the rest of the session.
    swaymsg 'unbindsym --locked space' >/dev/null 2>&1 || :
    swaymsg 'bindsym --locked space nop' >/dev/null 2>&1 || :
    trap 'swaymsg "unbindsym --locked space" >/dev/null 2>&1 || :' EXIT

    # The animated lock uses the greeter's exact QML. Fall back to Hyprlock
    # if Quickshell cannot start or exits without completing an unlock.
    if command -v quickshell >/dev/null && [ -f "$config/quickshell/dmon-lock/shell.qml" ] \
       && [ -r "$config/quickshell/dmon-lock/Petals.qml" ] && [ -r /etc/pam.d/hyprlock ]; then
      quickshell --no-duplicate --path "$config/quickshell/dmon-lock/shell.qml" >>"$log" 2>&1 &
      child=$!
      printf '%s quickshell\n' "$child" > "$state.pid"
      wait "$child"
      grep -aq 'DMON_LOCK released' "$log" && exit 0
    fi
    if command -v hyprlock >/dev/null; then
      hyprlock --grace 0 --immediate-render --no-fade-in \
        -c "$config/sway/graphite/hyprlock.conf" >>"$log" 2>&1 &
      child=$!
      printf '%s hyprlock\n' "$child" > "$state.pid"
      wait "$child" && exit 0
      # A crash after locking is handled by the compositor's session lock.
      grep -q 'onLockLocked called' "$log" && exit 1
    fi
    swaylock --ready-fd 3 -C "$config/swaylock/config" \
      3>"$state.ready" >>"$log" 2>&1 &
    child=$!
    printf '%s swaylock\n' "$child" > "$state.pid"
    wait "$child"
  ) >/dev/null 2>&1 9>&- &
fi

n=0
while [ "$n" -lt 100 ]; do
  if lock_ready; then
    if [ "${1:-}" != --lock-only ]; then
      "$config/sway/lock-power.sh" watch "$pid" >>"$R/graphite-lock-power.log" 2>&1 9>&- &
    fi
    exit 0
  fi
  sleep 0.05
  n=$((n + 1))
done
printf '%s\n' 'Dmon Lock: the compositor did not confirm the session lock.' >&2
exit 1
