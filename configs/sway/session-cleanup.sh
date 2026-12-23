#!/bin/sh
# Waits for this sway session to end, then stops the GRAPHITE background
# processes. Several hold single-instance locks, so a survivor would stop the
# next login from starting a fresh one.
R="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
exec 9>"$R/graphite-cleanup-$(basename "${SWAYSOCK:-default}").lock"
flock -n 9 || exit 0

# returns on the shutdown event, or when sway's socket closes
swaymsg -t subscribe '["shutdown"]' >/dev/null 2>&1
# still answering = the subscription failed, not a logout: leave everything be
sleep 1
swaymsg -t get_version >/dev/null 2>&1 && exit 0

for p in /proc/[0-9]*; do
  [ -O "$p" ] || continue
  cmd="$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null)"
  case "$cmd" in
    *"/dmon-daemon "*|*"/dmon-popups "*|*"swayidle -w"*)
      pid="${p#/proc/}"
      [ "$pid" != "$$" ] && kill "$pid" 2>/dev/null ;;
  esac
done
