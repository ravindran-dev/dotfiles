#!/bin/sh
# Sway keeps a floating dialog's top-left corner when Qt grows or shrinks it.
# Track its size while open so notices and Details keep the dialog centered.
runtime="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
exec 9>"$runtime/dmon-polkit-center-${SWAYSOCK##*/}.lock"
flock -n 9 || exit 0

sleep 0.15
previous=
while tree=$(swaymsg -r -t get_tree 2>/dev/null); do
    positions=$(printf '%s\n' "$tree" | jq -r '
        .nodes[] | select(.type == "output" and .name != "__i3") | .rect as $output
        | .. | objects | select(.app_id? == "org.kde.polkit-kde-authentication-agent-1")
        | [.id, ($output.x + ($output.width - .rect.width) / 2 | floor),
           ($output.y + ($output.height - .rect.height) / 2 | floor)] | @tsv')
    [ -n "$positions" ] || exit 0
    if [ "$positions" != "$previous" ]; then
        printf '%s\n' "$positions" | while read -r id x y; do
            swaymsg "[con_id=$id] move absolute position $x $y" >/dev/null 2>&1
        done
        previous=$positions
    fi
    sleep 0.25
done
