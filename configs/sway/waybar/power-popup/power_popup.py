#!/usr/bin/env python3
"""GRAPHITE power popup - opened by the waybar power module.

Same architecture as the Wi-Fi/Bluetooth/Volume/Calendar popups:
full-screen layer-shell click catcher, PID-file toggle (a second click
closes it), only one waybar popup open at a time.

Keys: Arrows/Tab = navigate, Enter/Space = run, l/s/e/r/p = quick action, Esc = close.
"""
import fcntl
import getpass
import os
import signal
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import warm  # noqa: E402  (warm-start, see warm.py)

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

import animations

RUN = f"/run/user/{os.getuid()}"
LOCK_PATH = f"{RUN}/power-popup.lock"
PID_PATH = f"{RUN}/power-popup.pid"
OTHER_PIDS = [
    f"{RUN}/{n}-popup.pid"
    for n in ("wifi", "bluetooth", "volume", "calendar", "hotspot", "wallpaper", "notifications", "media", "openwhispr")
]
CSS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles.css")

BAR_HEIGHT = 34 + 8 + 6   # waybar height (34) + margin-top (8) + gap (6)
GAP = 10                  # align flush with waybar's right margin (10)

SWAY_DIR = os.path.expanduser("~/.config/sway")

TOP_ACTIONS = [
    {
        "id": "lock",
        "icon": "\U000F033E",  # 󰌾
        "label": "Lock",
        "key": "L",
        "keyval": Gdk.KEY_l,
        "cmd": [os.path.join(SWAY_DIR, "lock.sh")],
    },
    {
        "id": "sleep",
        "icon": "\U000F0904",  # 󰤄
        "label": "Sleep",
        "key": "S",
        "keyval": Gdk.KEY_s,
        "cmd": ["sh", "-c", "sync && systemctl suspend"],
    },
    {
        "id": "logout",
        "icon": "\U000F0343",  # 󰍃
        "label": "Logout",
        "key": "E",
        "keyval": Gdk.KEY_e,
        "cmd": ["swaymsg", "exit"],
    },
]

BOTTOM_ACTIONS = [
    {
        "id": "reboot",
        "icon": "\U000F0709",  # 󰜉
        "label": "Reboot",
        "key": "R",
        "keyval": Gdk.KEY_r,
        "cmd": ["systemctl", "reboot"],
    },
    {
        "id": "shutdown",
        "icon": "\U000F0425",  # 󰐥
        "label": "Shutdown",
        "key": "P",
        "keyval": Gdk.KEY_p,
        "cmd": ["systemctl", "poweroff"],
    },
]


def _pid_of(path):
    try:
        pid = int(open(path).read().strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def _uptime_str():
    try:
        secs = int(float(open("/proc/uptime").read().split()[0]))
    except (OSError, ValueError, IndexError):
        return ""
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"up {days}d {hours}h"
    if hours > 0:
        return f"up {hours}h {mins}m"
    return f"up {mins}m"


def _label(text, *classes, xalign=0.0):
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(xalign)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


class PowerPopup(Gtk.Window):
    """Layer-shell Control-Center power popup anchored under the bar."""

    def __init__(self, on_closed):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_closed = on_closed
        self._buttons = []
        self._kb_index = None
        self._key_map = {a["keyval"]: a for a in (TOP_ACTIONS + BOTTOM_ACTIONS)}

        self.get_style_context().add_class("wifi-popup")
        self.set_decorated(False)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "wifi-popup")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        # Ignore waybar's exclusive zone so BAR_HEIGHT isn't counted twice
        GtkLayerShell.set_exclusive_zone(self, -1)
        for edge in (
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.BOTTOM,
            GtkLayerShell.Edge.LEFT,
        ):
            GtkLayerShell.set_anchor(self, edge, True)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_outside_click)
        self.connect("key-press-event", self._on_key)
        self.connect("realize", self._load_css)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.get_style_context().add_class("wifi-popup-panel")
        self._root.get_style_context().add_class("power-panel")
        self._root.set_halign(Gtk.Align.END)
        self._root.set_valign(Gtk.Align.START)
        self._root.set_margin_end(GAP)
        self.add(self._root)

        # Header: Session   user · up Xh Ym
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.get_style_context().add_class("power-header")
        head.pack_start(_label("Power", "title"), False, False, 0)
        up = _uptime_str()
        meta = f"{getpass.getuser()} · {up}" if up else getpass.getuser()
        sub = _label(meta, "subtitle", xalign=1.0)
        sub.set_hexpand(True)
        head.pack_end(sub, True, True, 0)
        self._root.pack_start(head, False, False, 0)

        sep = Gtk.Box()
        sep.get_style_context().add_class("wifi-separator")
        self._root.pack_start(sep, False, False, 0)

        grid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        grid.get_style_context().add_class("power-grid")

        # Top row: 3 square-ish tiles (Lock, Sleep, Logout)
        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_row.set_homogeneous(True)
        for action in TOP_ACTIONS:
            btn = self._build_tile(action)
            top_row.pack_start(btn, True, True, 0)
            self._buttons.append(btn)
        grid.pack_start(top_row, False, False, 0)

        # Bottom row: 2 wider danger action buttons (Reboot, Shutdown)
        bot_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bot_row.set_homogeneous(True)
        for action in BOTTOM_ACTIONS:
            btn = self._build_action_btn(action)
            bot_row.pack_start(btn, True, True, 0)
            self._buttons.append(btn)
        grid.pack_start(bot_row, False, False, 0)

        self._root.pack_start(grid, False, False, 0)

    def _build_tile(self, action):
        btn = Gtk.Button()
        btn.set_can_focus(False)
        btn.action = action
        btn.get_style_context().add_class("power-tile")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_valign(Gtk.Align.CENTER)
        box.pack_start(_label(action["icon"], "tile-icon", xalign=0.5), False, False, 0)
        box.pack_start(_label(action["label"], "tile-label", xalign=0.5), False, False, 0)
        box.pack_start(_label(action["key"], "tile-key", xalign=0.5), False, False, 0)
        btn.add(box)
        btn.connect("clicked", lambda _b, a=action: self._run_action(a))
        return btn

    def _build_action_btn(self, action):
        btn = Gtk.Button()
        btn.set_can_focus(False)
        btn.action = action
        btn.get_style_context().add_class("power-action")
        btn.get_style_context().add_class("danger")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        box.pack_start(_label(action["icon"], "action-icon", xalign=0.5), False, False, 0)
        lbl = _label(action["label"], "action-label", xalign=0.0)
        lbl.set_hexpand(True)
        box.pack_start(lbl, True, True, 0)
        key_lbl = _label(action["key"], "action-key", xalign=0.5)
        key_lbl.set_valign(Gtk.Align.CENTER)
        box.pack_end(key_lbl, False, False, 0)
        btn.add(box)
        btn.connect("clicked", lambda _b, a=action: self._run_action(a))
        return btn

    def _load_css(self, *_):
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(CSS_PATH)
        except GLib.Error as e:
            print(f"styles.css failed to load: {e}", file=sys.stderr)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def show_animated(self):
        animations._ensure_transparent(self, self._root)
        self.show_all()
        animations.fade_slide_in(self, self._root, BAR_HEIGHT)

    def _run_action(self, action):
        cmd = action["cmd"]
        self.close_popup(quit_now=False)
        subprocess.Popen(cmd, start_new_session=True)
        self.on_closed()

    def _set_kb_index(self, idx):
        if self._kb_index is not None:
            self._buttons[self._kb_index].get_style_context().remove_class("kb-active")
        self._kb_index = idx % len(self._buttons)
        self._buttons[self._kb_index].get_style_context().add_class("kb-active")

    def _on_outside_click(self, _w, event):
        target = Gtk.get_event_widget(event)
        if target is None:
            return False
        x, y = target.translate_coordinates(self, event.x, event.y)
        if x is None:
            return False
        a = self._root.get_allocation()
        if not (a.x <= x < a.x + a.width and a.y <= y < a.y + a.height):
            self.close_popup()
        return False

    def _on_key(self, _w, event):
        k = event.keyval
        if k == Gdk.KEY_Escape:
            self.close_popup()
            return True
        if k in (Gdk.KEY_Right, Gdk.KEY_Tab):
            self._set_kb_index(0 if self._kb_index is None else self._kb_index + 1)
            return True
        if k in (Gdk.KEY_Left, Gdk.KEY_ISO_Left_Tab):
            self._set_kb_index(len(self._buttons) - 1 if self._kb_index is None else self._kb_index - 1)
            return True
        if k == Gdk.KEY_Down:
            if self._kb_index is None:
                self._set_kb_index(0)
            elif self._kb_index < 3:
                self._set_kb_index(3 if self._kb_index < 2 else 4)
            else:
                self._set_kb_index(0 if self._kb_index == 3 else 2)
            return True
        if k == Gdk.KEY_Up:
            if self._kb_index is None:
                self._set_kb_index(len(self._buttons) - 1)
            elif self._kb_index >= 3:
                self._set_kb_index(0 if self._kb_index == 3 else 2)
            else:
                self._set_kb_index(3 if self._kb_index < 2 else 4)
            return True
        if k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            if self._kb_index is not None:
                self._run_action(self._buttons[self._kb_index].action)
            return True
        lower = Gdk.keyval_to_lower(k)
        if lower in self._key_map:
            self._run_action(self._key_map[lower])
            return True
        return False

    def close_popup(self, quit_now=True):
        self.destroy()
        if quit_now:
            self.on_closed()


def main():
    existing = _pid_of(PID_PATH)
    if existing:
        os.kill(existing, signal.SIGUSR1)
        return
    for p in OTHER_PIDS:
        other = _pid_of(p)
        if other:
            os.kill(other, signal.SIGUSR1)

    lock_fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    with open(PID_PATH, "w") as f:
        f.write(str(os.getpid()))

    def quit_app():
        try:
            os.remove(PID_PATH)
        except FileNotFoundError:
            pass
        warm.finish()

    popup = PowerPopup(quit_app)
    GLib.unix_signal_add(
        GLib.PRIORITY_HIGH,
        signal.SIGUSR1,
        lambda: (popup.close_popup(), GLib.SOURCE_REMOVE)[1],
    )
    popup.show_animated()
    Gtk.main()


if __name__ == "__main__":
    warm.serve_or_run(main)
