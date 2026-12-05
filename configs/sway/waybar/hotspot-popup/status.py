#!/usr/bin/env python3
"""Bar icon state for the hotspot. Kept apart from hotspot_popup.py so the
periodic poll doesn't load GTK."""
import json
import os
import subprocess

PROFILE = "Waybar-Hotspot"
CONCURRENT = "/run/graphite-hotspot/active"

concurrent = os.path.exists(CONCURRENT)
on = concurrent
if not on:
    try:
        out = subprocess.run(["nmcli", "-t", "-e", "no", "-f", "NAME", "connection", "show", "--active"],
                             capture_output=True, text=True, timeout=5).stdout
        on = PROFILE in out.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        pass
tip = ("Hotspot on" + (" - Wi-Fi stays connected" if concurrent else " - laptop offline")
       if on else "Hotspot off") + "\nLeft click: settings\nRight click: toggle"
print(json.dumps({"text": "on" if on else "off", "alt": "active" if on else "inactive",
                  "class": "active" if on else "inactive", "tooltip": tip}))
