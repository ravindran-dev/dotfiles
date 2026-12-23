#!/bin/bash
# Keep the Dmon bar alive for this sway session (started by exec_always).
#
# 1. Helpers refresh bar modules with `pkill -RTMIN+N -x waybar`. Until waybar
#    has installed its handlers, such a signal kills it (silently, no core
#    dump). Ignored signals stay ignored across exec, so ignoring them here
#    closes that window; waybar's own handlers then take over.
# 2. If waybar exits while sway is still running, start it again.
# A sway reload runs this again: the new copy replaces the old one and its bar.
set -u
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
W="$config_home/sway/waybar"
LOG_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/dmon"
LOG="$LOG_DIR/waybar.log"
name="dmon-waybar-$(basename "${SWAYSOCK:-default}")"
mkdir -p "$LOG_DIR"
log() { printf '%s dmon-bar: %s\n' "$(date '+%F %T')" "$*" >>"$LOG"; }

# Serialize handoffs from reloads and Hub visibility changes.
exec 8>"$R/$name-handoff.lock"
flock -w 10 8 || { log "another handoff is still running"; exit 1; }

# take over from the copy a previous (re)load started
old="$(cat "$R/$name.pid" 2>/dev/null)"
if [ -n "$old" ] && [ "$old" != "$$" ] && grep -qa "waybar-run.sh" "/proc/$old/cmdline" 2>/dev/null; then
  kill "$old" 2>/dev/null
fi
exec 9>"$R/$name.lock"
flock -w 10 9 || { log "another supervisor is still running"; exit 1; }
echo $$ >"$R/$name.pid"

# bars started some other way on this same display
strays() {
  for p in $(pgrep -u "$(id -u)" -x waybar); do
    env="$(tr '\0' '\n' <"/proc/$p/environ" 2>/dev/null)"
    grep -qxF "XDG_RUNTIME_DIR=$R" <<<"$env" && grep -qxF "WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-}" <<<"$env" && echo "$p"
  done
}
for p in $(strays); do kill "$p" 2>/dev/null; done
for _ in {1..20}; do [ -z "$(strays)" ] && break; sleep 0.1; done
for p in $(strays); do kill -KILL "$p" 2>/dev/null; done

if [[ -e "$config_home/dmon/waybar-hidden" ]]; then
  rm -f "$R/$name.pid"
  exit 0
fi

child=""
stop() {
  trap - TERM INT HUP
  if [ -n "$child" ]; then
    kill "$child" 2>/dev/null
    for _ in {1..20}; do kill -0 "$child" 2>/dev/null || break; sleep 0.1; done
    kill -KILL "$child" 2>/dev/null
  fi
  exit 0
}
trap stop TERM INT HUP
trap '' USR1 USR2
for ((n = $(kill -l RTMIN) + 1; n <= $(kill -l RTMAX); n++)); do trap '' "$n"; done
exec 8>&-

# the tray needs the sni-watcher on the bus first
for _ in {1..20}; do
  busctl --user status org.kde.StatusNotifierWatcher >/dev/null 2>&1 && break
  sleep 0.05
done

quick=0
modules="${GTK_MODULES:-}"
for module in "$HOME/.local/lib/dmon/waybar-file-drop.so" /usr/lib/dmon/waybar-file-drop.so; do
  if [ -r "$module" ]; then
    modules="${modules:+$modules:}$module"
    break
  fi
done
while :; do
  [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 1048576 ] && mv -f "$LOG" "$LOG.1"
  started=$SECONDS
  GTK_MODULES="$modules" waybar -c "$W/config" -s "$W/style.css" >>"$LOG" 2>&1 9>&- &
  child=$!
  wait "$child"; code=$?
  child=""
  # sway is gone: normal logout
  timeout 3 swaymsg -t get_version >/dev/null 2>&1 || exit 0
  if ((SECONDS - started < 10)); then quick=$((quick + 1)); else quick=0; fi
  log "waybar exited with code $code after $((SECONDS - started))s; restarting"
  if ((quick == 5)); then
    notify-send -a Dmon -u critical "The bar keeps stopping" "Retrying every 15 seconds. Details: $LOG" 2>/dev/null 9>&- &
  fi
  if ((quick >= 5)); then delay=15; else delay=0.5; fi
  sleep "$delay" 9>&- &
  wait $!
done
