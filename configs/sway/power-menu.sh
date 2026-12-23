#!/usr/bin/env bash
# Dmon power menu for Super+Shift+E and Super+Shift+Escape: opens the Dmon power
# popup (lock, sleep, log out, restart, shut down); a second press closes it.
exec "${XDG_CONFIG_HOME:-$HOME/.config}/sway/waybar/scripts/popup.sh" power
