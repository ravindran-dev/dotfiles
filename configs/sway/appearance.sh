#!/bin/sh
# Restore the generated desktop appearance on Sway startup and reload.
tokens="${XDG_CONFIG_HOME:-$HOME/.config}/dmon/theme/tokens.json"
mode="$(jq -r '.mode // empty' "$tokens" 2>/dev/null)"
[ "$mode" = light ] || mode=dark
schema=org.gnome.desktop.interface
gsettings set "$schema" color-scheme "prefer-$mode"

theme="$(jq -r '.icon_theme // empty' "$tokens" 2>/dev/null)"
if [ -n "$theme" ]; then
    gsettings set "$schema" gtk-theme "$theme"
    gsettings set "$schema" icon-theme "$theme"
fi

accent="$(jq -r '.portal_accent // empty' "$tokens" 2>/dev/null)"
if [ -n "$accent" ] && gsettings range "$schema" accent-color >/dev/null 2>&1; then
    gsettings set "$schema" accent-color "$accent"
fi
