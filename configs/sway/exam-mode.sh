#!/bin/bash
# Dmon Exam mode: keep the browser's fullscreen exam from being interrupted.
#   exam-mode.sh on | off | status | log
# on : no window may steal focus (a focus change makes Firefox leave fullscreen
#      and the exam site sees a "tab switch"), notifications muted, auto-lock
#      off, and every focus change is logged so a culprit can be named.
# off: everything restored.
S="${XDG_CONFIG_HOME:-$HOME/.config}/sway"
ST="${XDG_STATE_HOME:-$HOME/.local/state}/dmon"
RT="${XDG_RUNTIME_DIR:-/tmp}/dmon-exam"
LOG="$ST/exam-focus.log"
DMON="$(command -v dmon || printf '%s' "$HOME/.local/bin/dmon")"
mkdir -p "$ST"

case "$1" in
on)
  [ -f "$RT" ] && { echo "exam mode already on"; exit 0; }
  prev=$("$DMON" autolock status 2>/dev/null || echo off)
  printf 'autolock=%s\n' "$prev" > "$RT"
  swaymsg 'focus_on_window_activation none' >/dev/null
  command -v makoctl >/dev/null && makoctl mode -a do-not-disturb >/dev/null 2>&1
  [ "$prev" = on ] && "$DMON" autolock off >/dev/null 2>&1
  setsid -f sh -c 'echo $$ > "$2"; exec "$0" exam-log "$1"' "$S/dmon-run.sh" "$LOG" "$RT.pid" >/dev/null 2>&1
  echo "exam mode ON: focus-steal blocked, notifications muted, auto-lock off (log: $LOG)"
  ;;
off)
  [ -f "$RT" ] || { echo "exam mode is not on"; exit 0; }
  . "$RT"
  swaymsg 'focus_on_window_activation focus' >/dev/null
  command -v makoctl >/dev/null && makoctl mode -r do-not-disturb >/dev/null 2>&1
  [ "$autolock" = on ] && "$DMON" autolock on >/dev/null 2>&1
  [ -f "$RT.pid" ] && kill "$(cat "$RT.pid")" 2>/dev/null || true   # our logger only
  rm -f "$RT" "$RT.pid"
  echo "exam mode OFF (focus log kept: $LOG)"
  ;;
status) [ -f "$RT" ] && echo on || echo off ;;
log) tail -n "${2:-40}" "$LOG" ;;
*) echo "usage: exam-mode.sh on|off|status|log" >&2; exit 2 ;;
esac
