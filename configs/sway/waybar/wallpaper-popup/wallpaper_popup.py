#!/usr/bin/env python3
"""GRAPHITE wallpaper picker - Super+W (sway). The Hyprland WallpaperSelect
equivalent in this desktop's own popup style.

Thumbnail grid of ~/Pictures/wallpapers (sub-folders included), current
wallpaper marked, "Graphite filter" switch (greyscale + dimmed so any image
matches the theme), Random. Applies through awww with the Hyprland picker's
transition (see ~/.config/sway/wallpaper/wallpaper.py).

Keys: arrows move, Enter applies, R random, G toggles the filter, Esc closes.
"""
import fcntl
import os
import signal
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import warm  # noqa: E402  (warm-start, see warm.py)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib, GtkLayerShell  # noqa: E402

import animations  # noqa: E402

sys.path.insert(0, os.path.expanduser("~/.config/sway/wallpaper"))
import wallpaper as wp  # noqa: E402

RUN = f"/run/user/{os.getuid()}"
LOCK_PATH = f"{RUN}/wallpaper-popup.lock"
PID_PATH = f"{RUN}/wallpaper-popup.pid"
OTHER_PIDS = [f"{RUN}/{n}-popup.pid" for n in ("wifi", "bluetooth", "volume", "calendar", "hotspot")]
CSS_PATH = os.path.join(HERE, "styles.css")

TILE_W, TILE_H = 220, 124
COLUMNS = 4
RADIUS = 10


def _label(text, *classes, xalign=0.0):
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(xalign)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


def _rounded(cr, x, y, w, h, r):
    import math
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


class Tile(Gtk.FlowBoxChild):
    """Rounded thumbnail (cairo-clipped: GTK3 CSS can't round an image) + name."""

    def __init__(self, item, current, mono):
        super().__init__()
        self.item = item
        self.current = current
        self.mono = mono
        self.pixbuf = None
        self.get_style_context().add_class("wp-tile")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.area = Gtk.DrawingArea()
        self.area.set_size_request(TILE_W, TILE_H)
        self.area.connect("draw", self._draw)
        box.pack_start(self.area, False, False, 0)
        name = _label(item["name"], "wp-name", xalign=0.5)
        name.set_ellipsize(3)  # Pango.EllipsizeMode.END
        name.set_max_width_chars(24)
        box.pack_start(name, False, False, 0)
        self.add(box)
        self.set_tooltip_text(item["path"].replace(os.path.expanduser("~"), "~"))

    def set_thumb(self, path):
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, TILE_W, TILE_H, False)
            if self.mono:   # preview the graphite filter on the tile itself
                grey = pb.copy()
                pb.saturate_and_pixelate(grey, 0.0, False)
                pb = grey
            self.pixbuf = pb
        except GLib.Error:
            self.pixbuf = None
        self.area.queue_draw()

    def _draw(self, _w, cr):
        _rounded(cr, 0, 0, TILE_W, TILE_H, RADIUS)
        cr.clip()
        if self.pixbuf is not None:
            Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
            cr.paint()
            if self.mono:
                cr.set_source_rgba(0, 0, 0, 0.30)
                cr.paint()
        else:
            cr.set_source_rgb(0.10, 0.10, 0.11)
            cr.paint()
        cr.reset_clip()
        if self.current:
            _rounded(cr, 1, 1, TILE_W - 2, TILE_H - 2, RADIUS - 1)
            cr.set_source_rgba(0.89, 0.89, 0.90, 0.95)
            cr.set_line_width(2)
            cr.stroke()
            # small "current" dot
            cr.arc(TILE_W - 14, 14, 5, 0, 6.2832)
            cr.set_source_rgba(0.89, 0.89, 0.90, 0.95)
            cr.fill()
        return False


class WallpaperPopup(Gtk.Window):
    def __init__(self, on_closed):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_closed = on_closed
        self.state = wp.state()
        self.mono = bool(self.state.get("mono", False))
        self.busy = False

        self.get_style_context().add_class("wifi-popup")
        self.set_decorated(False)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "wifi-popup")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        for e in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT,
                  GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT):
            GtkLayerShell.set_anchor(self, e, True)
        GtkLayerShell.set_exclusive_zone(self, -1)
        # opened from the keyboard: take the keyboard so arrows/Enter work at once
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_outside_click)
        self.connect("key-press-event", self._on_key)
        self.connect("realize", self._load_css)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.get_style_context().add_class("wifi-popup-panel")
        self._root.get_style_context().add_class("wp-panel")
        self._root.set_halign(Gtk.Align.CENTER)
        self._root.set_valign(Gtk.Align.CENTER)
        self.add(self._root)
        self._build()

    # ---- chrome -----------------------------------------------------------
    def _load_css(self, *_):
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(CSS_PATH)
        except GLib.Error as e:
            print(f"styles.css failed to load: {e}", file=sys.stderr)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def show_animated(self):
        self.set_opacity(0.0)
        self.show_all()
        # slide 8 -> 16px: margins must stay >= 0 (negative ones make GTK warn)
        animations.fade_slide_in(self, self._root, 16, 8, 110)
        cur = next((t for t in self._tiles if t.current), self._tiles[0] if self._tiles else None)
        if cur:
            self._grid.select_child(cur)
            GLib.idle_add(lambda: (cur.grab_focus(), False)[1])

    # ---- layout -------------------------------------------------------------
    def _build(self):
        head = Gtk.Box(spacing=10)
        head.get_style_context().add_class("wifi-header")
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.pack_start(_label("Wallpapers", "title"), False, False, 0)
        self._status = _label("~/Pictures/wallpapers", "secondary")
        titles.pack_start(self._status, False, False, 0)
        head.pack_start(titles, True, True, 0)

        rnd = Gtk.Button(label="\U000F049D  Random")   # 󰒝
        rnd.get_style_context().add_class("hs-btn")
        rnd.connect("clicked", lambda *_: self._random())
        head.pack_end(rnd, False, False, 0)

        filt = Gtk.Box(spacing=8)
        filt.pack_start(_label("Graphite filter", "wp-filter-label"), False, False, 0)
        self._filter = Gtk.Switch()
        self._filter.set_active(self.mono)
        self._filter.set_valign(Gtk.Align.CENTER)
        self._filter.connect("notify::active", self._on_filter)
        filt.pack_start(self._filter, False, False, 0)
        head.pack_end(filt, False, False, 12)
        self._root.pack_start(head, False, False, 0)

        sep = Gtk.Box()
        sep.get_style_context().add_class("wifi-separator")
        self._root.pack_start(sep, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(TILE_H * 2 + 120)
        scroller.set_max_content_height(TILE_H * 3 + 170)
        scroller.set_propagate_natural_height(True)
        self._grid = Gtk.FlowBox()
        self._grid.get_style_context().add_class("wp-grid")
        self._grid.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._grid.set_max_children_per_line(COLUMNS)
        self._grid.set_min_children_per_line(COLUMNS)
        self._grid.set_homogeneous(True)
        self._grid.set_activate_on_single_click(True)
        self._grid.connect("child-activated", lambda _g, t: self._apply(t.item["path"]))
        scroller.add(self._grid)
        self._root.pack_start(scroller, True, True, 0)

        cur = self.state.get("path")
        self._tiles = []
        for item in wp.wallpapers():
            t = Tile(item, item["path"] == cur, self.mono)
            self._grid.add(t)
            self._tiles.append(t)

        hint = _label("↵ apply   ←↑↓→ move   R random   G filter   Esc close", "wp-hint", xalign=0.5)
        self._root.pack_start(hint, False, False, 0)
        threading.Thread(target=self._load_thumbs, daemon=True).start()

    def _load_thumbs(self):
        for t in self._tiles:
            try:
                path = wp.thumb(t.item["path"])
            except Exception:
                continue
            GLib.idle_add(t.set_thumb, path)

    # ---- actions ------------------------------------------------------------
    def _on_filter(self, sw, _p):
        self.mono = sw.get_active()
        for t in self._tiles:
            t.mono = self.mono
        threading.Thread(target=self._load_thumbs, daemon=True).start()

    def _apply(self, path):
        if self.busy:
            return
        try:
            big = os.path.getsize(path) > 8_000_000
        except OSError:
            self._status.set_text("That image no longer exists")
            return
        self.busy = True
        self._status.set_text("Preparing graphite version…" if self.mono and big else "Applying…")

        def work():
            try:
                wp.apply(path, self.mono)
                GLib.idle_add(self.close_popup)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(self._status.set_text, f"Failed: {e}")
                self.busy = False
        threading.Thread(target=work, daemon=True).start()

    def _random(self):
        import random
        cur = self.state.get("path")
        choices = [t.item["path"] for t in self._tiles if t.item["path"] != cur]
        if choices:
            self._apply(random.choice(choices))

    # ---- events ---------------------------------------------------------------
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
        if k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            # FlowBox's own Enter binding acts on its internal "cursor" child,
            # which focus moves don't set - apply the focused tile directly
            focus = self.get_focus()
            if isinstance(focus, Tile):
                self._apply(focus.item["path"])
                return True
            return False
        if k in (Gdk.KEY_r, Gdk.KEY_R):
            self._random()
            return True
        if k in (Gdk.KEY_g, Gdk.KEY_G):
            self._filter.set_active(not self._filter.get_active())
            return True
        return False

    def close_popup(self):
        self.destroy()
        self.on_closed()
        return False


def _pid_of(path):
    try:
        pid = int(open(path).read().strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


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

    popup = WallpaperPopup(quit_app)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1,
                         lambda: (popup.close_popup(), GLib.SOURCE_REMOVE)[1])
    popup.show_animated()
    Gtk.main()


if __name__ == "__main__":
    warm.serve_or_run(main)
