#!/usr/bin/env bash
# Dmon Clip (clipboard history). Kept for anything that still calls this path;
# the popup itself is waybar/clipboard-popup (Super+V).
exec "${XDG_CONFIG_HOME:-$HOME/.config}/sway/waybar/scripts/popup.sh" clipboard
