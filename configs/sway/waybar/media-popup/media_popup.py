#!/usr/bin/env python3
"""GRAPHITE Dynamic Island media player popup (opened from Waybar waves).

Single-click on `custom/media` toggles this popup; double-click focuses the
player window.
"""
import fcntl
import os
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, HERE)
sys.path.insert(0, SCRIPTS)

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
LOCK_PATH = f"{RUN}/media-popup.lock"
PID_PATH = f"{RUN}/media-popup.pid"
OTHER_PIDS = [
    f"{RUN}/{n}-popup.pid"
    for n in ("wifi", "bluetooth", "volume", "calendar", "hotspot", "wallpaper", "notifications", "ai-usage")
]
CSS_PATH = os.path.join(HERE, "styles.css")
BAR_HEIGHT = 34 + 8 + 6
GAP = 1460


def _pid_of(path):
    try:
        pid = int(open(path).read().strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def main():
    import warm
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell
    import animations
    from media_island import DynamicIslandPlayer

    class MediaPopup(Gtk.Window):
        def __init__(self, on_closed):
            super().__init__(type=Gtk.WindowType.TOPLEVEL)
            self.on_closed = on_closed

            self.get_style_context().add_class("wifi-popup")
            self.set_decorated(False)
            visual = self.get_screen().get_rgba_visual()
            if visual:
                self.set_visual(visual)
            self.set_app_paintable(True)

            GtkLayerShell.init_for_window(self)
            GtkLayerShell.set_namespace(self, "wifi-popup")
            GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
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
            self._root.get_style_context().add_class("media-panel")
            self._root.set_halign(Gtk.Align.END)
            self._root.set_valign(Gtk.Align.START)
            self.add(self._root)

            self._island = DynamicIslandPlayer(compact=False, on_focus=self.close_popup)
            self._root.pack_start(self._island, False, False, 0)

            self._anim_id = GLib.timeout_add(120, self._island.tick)
            self._poll_id = GLib.timeout_add_seconds(1, lambda: (self._island.refresh(), True)[1])

        def _load_css(self, *_):
            provider = Gtk.CssProvider()
            try:
                provider.load_from_path(CSS_PATH)
                Gtk.StyleContext.add_provider_for_screen(
                    Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
            except GLib.Error:
                pass

        def show_animated(self):
            animations.show_at_pointer(self, self._root, BAR_HEIGHT, GAP)

        def _on_outside_click(self, _w, event):
            target = Gtk.get_event_widget(event)
            if target is None:
                return False
            x, y = target.translate_coordinates(self, event.x, event.y)
            if x is None:
                return False
            alloc = self._root.get_allocation()
            if not (alloc.x <= x < alloc.x + alloc.width and alloc.y <= y < alloc.y + alloc.height):
                self.close_popup()
            return False

        def _on_key(self, _w, event):
            if event.keyval == Gdk.KEY_Escape:
                self.close_popup()
                return True
            if event.keyval == Gdk.KEY_space:
                self._island._act("play-pause")
                return True
            if event.keyval == Gdk.KEY_Left:
                self._island.seek_delta(-5)
                return True
            if event.keyval == Gdk.KEY_Right:
                self._island.seek_delta(5)
                return True
            return False

        def close_popup(self):
            for sid in (self._anim_id, self._poll_id):
                if sid:
                    GLib.source_remove(sid)
            self.destroy()
            self.on_closed()
            return False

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

    win = MediaPopup(quit_app)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1, lambda: (win.close_popup(), GLib.SOURCE_REMOVE)[1])
    win.show_animated()
    Gtk.main()


if __name__ == "__main__":
    import warm
    warm.serve_or_run(main)
