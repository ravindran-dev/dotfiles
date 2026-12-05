#!/usr/bin/env python3
"""GRAPHITE calendar popup - opened by the waybar clock (replaces the old
`kitty -e cal -3` window). Same architecture as the Wi-Fi/Bluetooth/Volume
popups: full-screen layer-shell click catcher, PID-file toggle (a second
click closes it), only one waybar popup open at a time.

Keys: Left/Right or scroll = month, Up/Down = year, t / Home = today, Esc = close.
"""
import calendar
import datetime as dt
import fcntl
import os
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import warm  # noqa: E402  (warm-start, see warm.py)

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

import animations

RUN = "/run/user/{}".format(os.getuid())
LOCK_PATH = f"{RUN}/calendar-popup.lock"
PID_PATH = f"{RUN}/calendar-popup.pid"
OTHER_PIDS = [f"{RUN}/{n}-popup.pid" for n in ("wifi", "bluetooth", "volume", "hotspot", "openwhispr")]
CSS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "styles.css")

BAR_HEIGHT = 34 + 8 + 6   # waybar height + margin-top + gap (same as other popups)
GAP = 10                  # clock is the right-most module; align with bar edge
FIRST_WEEKDAY = calendar.MONDAY


def _pid_of(path):
    try:
        pid = int(open(path).read().strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def _label(text, *classes, xalign=0.5):
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(xalign)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


class CalendarPopup(Gtk.Window):
    def __init__(self, on_closed):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_closed = on_closed
        today = dt.date.today()
        self.year, self.month = today.year, today.month
        self.cal = calendar.Calendar(FIRST_WEEKDAY)

        self.get_style_context().add_class("wifi-popup")
        self.set_decorated(False)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "wifi-popup")  # shares swayfx blur rule
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT,
                     GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT):
            GtkLayerShell.set_anchor(self, edge, True)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.SCROLL_MASK)
        self.connect("button-press-event", self._on_outside_click)
        self.connect("key-press-event", self._on_key)
        self.connect("scroll-event", self._on_scroll)
        self.connect("realize", self._load_css)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.get_style_context().add_class("wifi-popup-panel")
        self._root.get_style_context().add_class("cal-panel")
        self._root.set_halign(Gtk.Align.END)
        self._root.set_valign(Gtk.Align.START)
        self._root.set_margin_end(GAP)
        self.add(self._root)

        # header: ‹  November 2026  ›
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        head.get_style_context().add_class("wifi-header")
        self._prev = self._nav_button("\U000F0141", -1)   # 󰅁
        self._next = self._nav_button("\U000F0142", +1)   # 󰅂
        self._title = _label("", "title", "cal-title")
        self._title.set_hexpand(True)
        head.pack_start(self._prev, False, False, 0)
        head.pack_start(self._title, True, True, 0)
        head.pack_end(self._next, False, False, 0)
        self._root.pack_start(head, False, False, 0)

        self._grid = Gtk.Grid(column_homogeneous=True, row_spacing=2, column_spacing=2)
        self._grid.get_style_context().add_class("cal-grid")
        self._root.pack_start(self._grid, False, False, 0)

        sep = Gtk.Box()
        sep.get_style_context().add_class("wifi-separator")
        self._root.pack_start(sep, False, False, 0)

        self._footer = _label("", "secondary", "cal-footer", xalign=0.0)
        self._root.pack_start(self._footer, False, False, 0)

        self._render()
        self._tick()
        GLib.timeout_add_seconds(1, self._tick)

    # ---- chrome -------------------------------------------------------
    def _load_css(self, *_):
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(CSS_PATH)
        except GLib.Error as e:
            print(f"styles.css failed to load: {e}", file=sys.stderr)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def _nav_button(self, glyph, delta):
        b = Gtk.Button(label=glyph)
        b.get_style_context().add_class("wifi-flat")
        b.get_style_context().add_class("cal-nav")
        b.connect("clicked", lambda *_: self._shift(delta))
        return b

    def show_animated(self):
        animations.show_at_pointer(self, self._root, BAR_HEIGHT, GAP)

    # ---- content ------------------------------------------------------
    def _render(self):
        for child in self._grid.get_children():
            self._grid.remove(child)
        today = dt.date.today()
        self._title.set_text(dt.date(self.year, self.month, 1).strftime("%B %Y"))

        self._grid.attach(_label("wk", "cal-week", "cal-head"), 0, 0, 1, 1)
        for i, wd in enumerate(self.cal.iterweekdays()):
            cls = ["cal-head"] + (["cal-weekend"] if wd >= 5 else [])
            self._grid.attach(_label(calendar.day_abbr[wd][:2], *cls), i + 1, 0, 1, 1)

        weeks = self.cal.monthdatescalendar(self.year, self.month)
        while len(weeks) < 6:  # constant height while paging months
            last = weeks[-1][-1]
            weeks.append([last + dt.timedelta(days=d) for d in range(1, 8)])
        for r, week in enumerate(weeks, start=1):
            self._grid.attach(_label(f"{week[0].isocalendar()[1]:02d}", "cal-week"), 0, r, 1, 1)
            for c, day in enumerate(week):
                cls = ["cal-day"]
                if day.month != self.month:
                    cls.append("cal-other")
                elif day.weekday() >= 5:
                    cls.append("cal-weekend")
                if day == today:
                    cls.append("cal-today")
                self._grid.attach(_label(str(day.day), *cls), c + 1, r, 1, 1)
        self._grid.show_all()

    def _tick(self):
        now = dt.datetime.now().astimezone()
        utc = dt.datetime.now(dt.timezone.utc)
        self._footer.set_text(
            f"{now:%a %d %b  %H:%M:%S}  ·  {now.tzname()}\n"
            f"UTC {utc:%H:%M}  ·  week {now.isocalendar()[1]:02d}  ·  day {now.timetuple().tm_yday:03d}  ·  "
            f"epoch {int(now.timestamp())}")
        return True

    def _shift(self, months):
        m = self.year * 12 + (self.month - 1) + months
        self.year, self.month = divmod(m, 12)
        self.month += 1
        self._render()

    def _today(self):
        t = dt.date.today()
        self.year, self.month = t.year, t.month
        self._render()

    # ---- events -------------------------------------------------------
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

    def _on_scroll(self, _w, event):
        d = event.direction
        if d == Gdk.ScrollDirection.SMOOTH:
            _, dx, dy = event.get_scroll_deltas()
            d = Gdk.ScrollDirection.DOWN if dy > 0 else Gdk.ScrollDirection.UP
        self._shift(1 if d == Gdk.ScrollDirection.DOWN else -1)
        return True

    def _on_key(self, _w, event):
        k = event.keyval
        if k == Gdk.KEY_Escape:
            self.close_popup()
        elif k in (Gdk.KEY_Left, Gdk.KEY_h):
            self._shift(-1)
        elif k in (Gdk.KEY_Right, Gdk.KEY_l):
            self._shift(1)
        elif k in (Gdk.KEY_Up, Gdk.KEY_k):
            self._shift(-12)
        elif k in (Gdk.KEY_Down, Gdk.KEY_j):
            self._shift(12)
        elif k in (Gdk.KEY_t, Gdk.KEY_Home):
            self._today()
        return False

    def close_popup(self):
        self.destroy()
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
        # hard exit, same reason as the other popups (Gtk.main can hang on teardown)
        try:
            os.remove(PID_PATH)
        except FileNotFoundError:
            pass
        warm.finish()

    popup = CalendarPopup(quit_app)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1,
                         lambda: (popup.close_popup(), GLib.SOURCE_REMOVE)[1])
    popup.show_animated()
    Gtk.main()


if __name__ == "__main__":
    warm.serve_or_run(main)
