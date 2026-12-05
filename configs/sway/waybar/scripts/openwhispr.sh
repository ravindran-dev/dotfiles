#!/usr/bin/env bash
# GRAPHITE waybar button for OpenWhispr (voice dictation).
#   status  -> JSON for waybar: off | ready | recording
#   toggle  -> start/stop dictation (or launch the app if it isn't running)
#   agent   -> start/stop the voice agent
#   panel   -> open the Control Panel
set -u
BIN=/opt/openwhispr/open-whispr
CTL="$(dirname "$(readlink -f "$0")")/openwhispr-ctl.py"
GLYPH=$''   # OpenWhisprFont logo
running() { pgrep -f "^$BIN" >/dev/null 2>&1; }

case "${1:-status}" in
  status)
    if ! running; then
      cls=off; tip="OpenWhispr is not running\nClick: launch"
    elif [[ "$(cat "/run/user/$(id -u)/openwhispr.state" 2>/dev/null)" == listening ]]; then
      cls=recording; tip="Listening…\nClick: stop dictation"
    else
      cls=ready; tip="OpenWhispr ready\nClick: dictate  ·  Super+\`\nRight-click: control panel"
    fi
    printf '{"text":"<span font_family=\\"OpenWhisprFont\\">%s</span>","class":"%s","tooltip":"%s"}\n' "$GLYPH" "$cls" "$tip"
    ;;
  image)
    # waybar image module: line 1 = image path, line 2 = tooltip
    ICONS="$(dirname "$(readlink -f "$0")")/../icons"
    if ! running; then
      printf '%s\n%s\n' "$ICONS/ow-off.png" "OpenWhispr is not running - click for options"
    elif [[ "$(cat "/run/user/$(id -u)/openwhispr.state" 2>/dev/null)" == listening ]]; then
      printf '%s\n%s\n' "$ICONS/ow-listening.png" "Listening… - Super+\` to finish"
    else
      printf '%s\n%s\n' "$ICONS/ow-ready.png" "OpenWhispr ready - click for controls · Super+\` dictates"
    fi
    ;;
  toggle)
    if running; then python3 "$CTL" dictate || notify-send "OpenWhispr" "Couldn't reach the app's tray menu"
    else setsid -f "$BIN" >/dev/null 2>&1; fi
    ;;
  agent)
    running && python3 "$CTL" agent
    ;;
  popup)
    exec python3 "$(dirname "$(readlink -f "$0")")/../openwhispr-popup/openwhispr_popup.py"
    ;;
  panel)
    if running; then python3 "$CTL" panel; else setsid -f "$BIN" >/dev/null 2>&1; fi
    ;;
esac
