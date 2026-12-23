#!/usr/bin/env bash
# AI Usage Monitor - user-level install (no root needed).
#   scripts/install.sh            install / update + start the service
# Installs to ~/.local/share/ai-usage, launchers to ~/.local/bin, a user
# systemd unit (starts at login), and prints the Waybar / compositor snippets.
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${AI_USAGE_HOME:-$HOME/.local/share/ai-usage}"
BIN="$HOME/.local/bin"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

need() { command -v "$1" >/dev/null || { echo "missing dependency: $1 ($2)"; MISSING=1; }; }
MISSING=0
need notify-send "libnotify"
need waybar "waybar"
need curl "curl"
for program in dmon-daemon dmon-popups; do
  [[ -x $HOME/.local/lib/dmon/$program ]] || { echo "missing: $program (run ../install-dmon.sh first)"; MISSING=1; }
done
[[ $MISSING == 0 ]] || exit 1

echo "==> installing to $DEST"
mkdir -p "$DEST" "$BIN" "$UNIT_DIR"
# the programs are part of Dmon; what an earlier Python version left goes away
rm -rf "${DEST:?}"/{collectors,config,daemon,notifications,waybar-module,common.py,waybar_text.py,__pycache__}
rm -rf "$DEST"/popup/{__pycache__,ai_usage_popup.py,animations.py,warm.py}
mkdir -p "$DEST/popup"
cp "$SRC/popup/styles.css" "$DEST/popup/"
for d in icons waybar scripts; do
  rm -rf "${DEST:?}/$d"; cp -r "$SRC/$d" "$DEST/$d"
done
cp "$SRC/README.md" "$DEST/"
install -m755 "$SRC/scripts/ai-usage-popup" "$BIN/ai-usage-popup"
install -m755 "$SRC/scripts/ai-usage-refresh" "$BIN/ai-usage-refresh"

echo "==> user service"
install -m644 "$SRC/systemd/ai-usage.service" "$UNIT_DIR/ai-usage.service"
systemctl --user daemon-reload
systemctl --user enable ai-usage.service >/dev/null
systemctl --user restart ai-usage.service
sleep 1
systemctl --user is-active --quiet ai-usage.service && echo "    ai-usage.service running (starts at every login)" \
  || { echo "    service failed - journalctl --user -u ai-usage"; exit 1; }

# a popup process of the Python version would keep running the old code
for p in $(pgrep -u "$(id -u)" -f -- "ai_usage_popup.py --serve" || true); do
  [[ "$(cat "/proc/$p/comm" 2>/dev/null)" == python3 ]] && kill "$p" 2>/dev/null || true
done

cat <<MSG

==> Waybar: add the module to your config and "custom/ai-usage" to a modules list:
$(sed 's/^/    /' "$SRC/waybar/module.jsonc")

==> Waybar CSS (append to style.css):
$(sed "s/^/    /; s|/home/ravi/.local/share/ai-usage|$DEST|g" "$SRC/waybar/style.css")

==> Compositor autostart for an instant popup (optional; it also works cold):
    sway:     nothing to do with Dmon; otherwise exec ~/.local/bin/ai-usage-popup --serve
    Hyprland: see $DEST/waybar/hyprland.conf

Reload waybar afterwards (pkill -SIGUSR2 waybar).
MSG
