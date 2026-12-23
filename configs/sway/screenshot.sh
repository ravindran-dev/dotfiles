#!/bin/sh
# Capture a screenshot with grim (+ slurp for area) and show the Dmon Capture
# interactive toast with clickable Copy and Delete buttons.
set -u

mode="${1:-full}"
dir="$HOME/Pictures"
run="$(dirname "$0")/dmon-run.sh"
umask 077

save_capture() {
  prefix="$1"
  shift
  mkdir -p "$dir" || return 1
  file="$(mktemp "$dir/$prefix-$(date +%F-%H-%M-%S)-XXXXXX.png")" || return 1
  if ! grim "$@" "$file" || [ ! -s "$file" ]; then
    rm -f -- "$file"
    return 1
  fi
}

shutter() {
  shutter_sound="/usr/share/sounds/freedesktop/stereo/camera-shutter.oga"
  [ -r "$shutter_sound" ] || return 0
  shutter_enabled="$("$run" config sound.screenshot true 2>/dev/null || echo true)"
  [ "$shutter_enabled" = "true" ] || return 0
  shutter_player="$(command -v pw-play || command -v paplay || true)"
  [ -n "$shutter_player" ] || return 0
  "$shutter_player" "$shutter_sound" >/dev/null 2>&1 &
}

case "$mode" in
  full)
    save_capture screenshot || exit 1
    wl-copy --type image/png < "$file" || exit 1
    shutter
    ;;
  area)
    geom="$(slurp 2>/dev/null)" || exit 0
    save_capture area -g "$geom" || exit 1
    shutter
    ;;
  area-copy)
    geom="$(slurp 2>/dev/null)" || exit 0
    save_capture area -g "$geom" || exit 1
    shutter
    wl-copy --type image/png < "$file" || exit 1
    ;;
  clip)
    geom="$(slurp 2>/dev/null)" || exit 0
    file="$(mktemp "${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/dmon-screenshot.XXXXXXXX")" || exit 1
    trap 'rm -f -- "$file"' EXIT
    grim -t png -g "$geom" "$file" && [ -s "$file" ] || exit 1
    wl-copy --type image/png < "$file" || exit 1
    shutter
    notify-send -a "Screenshot" -t 10000 "Screenshot copied" "Copied selection to clipboard"
    exit 0
    ;;
  *)
    exit 1
    ;;
esac

"$run" screenshot-toast "$file" >/dev/null 2>&1 &
