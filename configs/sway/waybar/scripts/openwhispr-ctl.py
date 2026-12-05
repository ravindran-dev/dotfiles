#!/usr/bin/env python3
"""Control OpenWhispr on sway through its tray menu.

OpenWhispr only exports its com.openwhispr.App D-Bus service in GNOME or
Hyprland mode (on Hyprland it also rewrites hyprland.conf), so on sway the
`dbus-send ... Toggle` binds reach nothing. Its tray icon, however, always
publishes a dbusmenu with "Start listening" / "Ask assistant" / "Start meeting
recording". This clicks those items over D-Bus - the same thing a tray click
does - after finding the item by label (ids and bus names change per run).

    openwhispr-ctl.py dictate | agent | meeting   -> toggle that mode
    openwhispr-ctl.py show | panel               -> dictation pill / control panel
    openwhispr-ctl.py state                      -> idle | listening | meeting | off
    openwhispr-ctl.py watch                      -> write state to STATE_FILE every 1 s

`watch` exists because waybar's tray IS the StatusNotifierWatcher: querying
it from waybar's own (synchronous) image-module exec deadlocks the bar. The
daemon runs outside waybar; the bar only reads the file.
"""
import sys
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

WATCHERS = [("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher"),
            ("org.freedesktop.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.freedesktop.StatusNotifierWatcher")]
MATCH = {
    "dictate": ("start listening", "stop listening"),
    "agent": ("ask assistant", "stop assistant", "stop asking"),
    "meeting": ("start meeting", "stop meeting"),
    "show": ("show dictation panel", "hide dictation panel"),
    "panel": ("open control panel",),
    "quit": ("quit openwhispr",),
}

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
STATE_FILE = f"/run/user/{__import__('os').getuid()}/openwhispr.state"


def call(name, path, iface, method, args=None, sig=None, timeout=1500):
    return bus.call_sync(name, path, iface, method, args, GLib.VariantType(sig) if sig else None,
                         Gio.DBusCallFlags.NONE, timeout, None)


def prop(name, path, iface, key):
    return call(name, path, "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", (iface, key)), "(v)").unpack()[0]


def tray_items():
    for svc, path, iface in WATCHERS:
        try:
            return prop(svc, path, iface, "RegisteredStatusNotifierItems")
        except GLib.Error:
            continue
    return []


def _whispr_pids():
    import os
    pids = set()
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                with open(f"/proc/{p}/cmdline", "rb") as f:
                    if b"open-whispr" in f.read():
                        pids.add(int(p))
            except OSError:
                pass
    return pids


def direct_items():
    """OpenWhispr's tray objects found straight on the bus - works even when
    the StatusNotifierWatcher (waybar) restarted and the app never
    re-registered its icon with the new watcher."""
    pids = _whispr_pids()
    if not pids:
        return []
    names = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                 "ListNames", None, "(as)").unpack()[0]
    found = []
    for name in names:
        if not name.startswith(":"):
            continue
        try:
            pid = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                       "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)").unpack()[0]
        except GLib.Error:
            continue
        if pid in pids:
            found.append(name + "/StatusNotifierItem")
    return found


def find_menu():
    """(bus_name, menu_path) of OpenWhispr's tray menu, or None."""
    found = _find_registered()
    if found:
        return found
    # Electron unexports the icon's properties when the watcher it registered
    # with goes away (waybar restart) but keeps the menu itself - use that,
    # confirmed by its labels.
    for item in direct_items():
        name = item.split("/", 1)[0]
        try:
            labels = " ".join(l.lower() for _, l in menu_items(name, "/com/canonical/dbusmenu"))
        except GLib.Error:
            continue
        if "listening" in labels and "openwhispr" in labels:
            return name, "/com/canonical/dbusmenu"
    return None


def _find_registered():
    for item in tray_items():
        name, _, path = item.partition("/")
        path = "/" + path if path else "/StatusNotifierItem"
        for iface in ("org.kde.StatusNotifierItem", "org.freedesktop.StatusNotifierItem"):
            try:
                ident = (prop(name, path, iface, "Id") or "") + " " + (prop(name, path, iface, "Title") or "")
                if "whispr" not in ident.lower():
                    break
                return name, prop(name, path, iface, "Menu")
            except GLib.Error:
                continue
    return None


def menu_items(name, menu_path):
    layout = call(name, menu_path, "com.canonical.dbusmenu", "GetLayout",
                  GLib.Variant("(iias)", (0, -1, [])), "(u(ia{sv}av))").unpack()[1]
    out = []

    def walk(node):
        item_id, props, kids = node
        label = props.get("label", "")
        if label:
            out.append((item_id, label.replace("_", "")))
        for k in kids:
            walk(k)
    walk(layout)
    return out


def current_state():
    found = find_menu()
    if not found:
        return "off"
    labels = [l.lower() for _, l in menu_items(*found)]
    if any(l.startswith("stop listening") for l in labels):
        return "listening"
    if any(l.startswith("stop meeting") for l in labels):
        return "meeting"
    return "idle"


def watch():
    import fcntl
    import os
    lock = open(STATE_FILE + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # already watching
    last = None
    while True:
        try:
            st = current_state()
        except GLib.Error:
            st = "off"
        if st != last:
            tmp = STATE_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(st + "\n")
            os.replace(tmp, STATE_FILE)
            last = st
        # 1 s while the app runs (listening indicator), lazy while it doesn't
        saver = os.path.exists(os.path.join(os.path.dirname(STATE_FILE), "graphite-saver"))
        time.sleep((15 if saver else 5) if st == "off" else 1)


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "state"
    if action == "watch":
        return watch()
    found = find_menu()
    if not found:
        print("off")
        return 1
    name, menu_path = found
    items = menu_items(name, menu_path)
    labels = [l.lower() for _, l in items]

    if action == "state":
        if any(l.startswith("stop listening") for l in labels):
            print("listening")
        elif any(l.startswith("stop meeting") for l in labels):
            print("meeting")
        else:
            print("idle")
        return 0

    wanted = MATCH.get(action)
    if not wanted:
        print(f"unknown action {action!r}", file=sys.stderr)
        return 2
    for item_id, label in items:
        if label.lower().startswith(wanted):
            call(name, menu_path, "com.canonical.dbusmenu", "Event",
                 GLib.Variant("(isvu)", (item_id, "clicked", GLib.Variant("s", ""), int(time.time()))))
            return 0
    print(f"no menu item for {action}: {labels}", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
