#!/usr/bin/env python3
"""GRAPHITE Live Network Speedometer Popup — on-demand, zero background daemon.

Features:
- Auto-detects active Wi-Fi or wired Ethernet interface.
- Speed Test mode (--test): immediately activates multi-stream download/upload
  + latency test driving the Cairo speedometer gauge live.
- Live Monitor mode: lightweight 500ms sysfs RX/TX sampling + rolling sparkline.
- Exits cleanly on close (0 MB RAM / 0% CPU when closed); tick callback runs
  only while the needle is animating.
"""
import collections
import fcntl
import math
import os
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango, PangoCairo  # noqa: E402
import cairo  # noqa: E402

import animations  # noqa: E402

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
LOCK_PATH = f"{RUN}/netspeed-popup.lock"
PID_PATH = f"{RUN}/netspeed-popup.pid"
CSS_PATH = os.path.join(HERE, "styles.css")

IGNORE_PREFIXES = ("lo", "veth", "docker", "br-", "virbr", "p2p-")

SCALE_100 = [0, 1, 5, 10, 20, 30, 50, 75, 100]
SCALE_1000 = [0, 10, 25, 50, 100, 250, 500, 750, 1000]

DL_GRADIENT = [
    (0.00, (0.22, 0.60, 1.00)),   # #3898ff sky blue
    (0.35, (0.37, 0.93, 0.94)),   # #5eedf0 aqua cyan
    (0.68, (0.45, 0.96, 0.78)),   # #73f5c7 mint
    (1.00, (0.55, 0.96, 0.48)),   # #8cf57a bright green
]

UL_GRADIENT = [
    (0.00, (0.39, 0.40, 0.95)),   # #6366f1 indigo
    (0.50, (0.66, 0.33, 0.97)),   # #a855f7 violet
    (1.00, (0.93, 0.28, 0.60)),   # #ec4899 magenta
]


def _read_str(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _read_int(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _iface_ipv4(iface):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        res = fcntl.ioctl(
            s.fileno(),
            0x8915,
            struct.pack("256s", iface[:15].encode("utf-8")),
        )
        s.close()
        return socket.inet_ntoa(res[20:24])
    except OSError:
        return ""


def _active_iface():
    candidates = []
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as f:
            for line in f.readlines()[1:]:
                parts = line.split()
                if len(parts) < 8:
                    continue
                iface, dest, flags = parts[0], parts[1], int(parts[3], 16)
                metric = int(parts[6]) if parts[6].isdigit() else 9999
                if dest == "00000000" and (flags & 0x1):
                    candidates.append((metric, iface))
    except OSError:
        pass
    candidates.sort(key=lambda x: x[0])
    for _, iface in candidates:
        if _read_str(f"/sys/class/net/{iface}/operstate") in ("up", "unknown"):
            kind = "wifi" if os.path.isdir(f"/sys/class/net/{iface}/wireless") else "wired"
            return iface, kind
    try:
        for iface in sorted(os.listdir("/sys/class/net")):
            if iface.startswith(IGNORE_PREFIXES):
                continue
            if _read_str(f"/sys/class/net/{iface}/operstate") == "up":
                kind = "wifi" if os.path.isdir(f"/sys/class/net/{iface}/wireless") else "wired"
                return iface, kind
    except OSError:
        pass
    return None, None


def _wifi_ssid(iface):
    try:
        out = subprocess.check_output(
            ["iwgetid", iface, "-r"], stderr=subprocess.DEVNULL, text=True, timeout=1.0
        ).strip()
        if out:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def _link_speed_label(iface, kind):
    if kind == "wired":
        spd = _read_str(f"/sys/class/net/{iface}/speed")
        if spd and spd.isdigit() and int(spd) > 0:
            return f"{spd} Mbps link"
        return "Ethernet"
    try:
        out = subprocess.check_output(
            ["iw", "dev", iface, "link"], stderr=subprocess.DEVNULL, text=True, timeout=1.0
        )
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("tx bitrate:"):
                return line.split(":", 1)[1].strip().split()[0] + " Mbps link"
    except (OSError, subprocess.SubprocessError):
        pass
    return "Wi-Fi"


def _fmt_mbps(val):
    if val >= 100.0:
        return f"{val:.1f} Mbps"
    return f"{val:.2f} Mbps"


def _fmt_bytes(num):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024.0 or unit == "TB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= 1024.0
    return f"{num:.1f} TB"


def _lerp_color(stops, t):
    t = max(0.0, min(1.0, t))
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            f = (t - t0) / max(1e-6, t1 - t0)
            return (
                c0[0] + (c1[0] - c0[0]) * f,
                c0[1] + (c1[1] - c0[1]) * f,
                c0[2] + (c1[2] - c0[2]) * f,
            )
    return stops[-1][1]


def _value_to_fraction(val, ticks):
    if val <= ticks[0]:
        return 0.0
    if val >= ticks[-1]:
        return 1.0
    n_seg = len(ticks) - 1
    for i in range(n_seg):
        lo, hi = ticks[i], ticks[i + 1]
        if val <= hi:
            local = (val - lo) / max(1e-6, hi - lo)
            return (i + local) / n_seg
    return 1.0


class SpeedometerGauge(Gtk.DrawingArea):
    """Anti-aliased Ookla-style speedometer gauge rendered via Cairo + PangoCairo.

    Runs its frame-clock tick callback ONLY while the needle is moving so idle
    CPU usage stays ~0%.
    """

    START_DEG = 140.0
    END_DEG = 400.0

    def __init__(self):
        super().__init__()
        self.set_size_request(430, 266)
        self._target_mbps = 0.0
        self._display_mbps = 0.0
        self._target_frac = 0.0
        self._display_frac = 0.0
        self._direction = "down"
        self._scale_1g = False
        self._high_hold_until = 0.0
        self._last_tick_us = None
        self._tick_id = None
        self._font_cache = {}
        self.connect("draw", self._on_draw)

    def _ensure_animating(self):
        if self._tick_id is None:
            self._last_tick_us = None
            self._tick_id = self.add_tick_callback(self._on_frame)

    def stop(self):
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def set_reading(self, mbps, direction="down"):
        mbps = max(0.0, float(mbps))
        prev_dir = self._direction
        self._target_mbps = mbps
        self._direction = direction
        now = time.monotonic()
        if mbps > 102.0:
            self._scale_1g = True
            self._high_hold_until = now + 4.0
        elif self._scale_1g and mbps < 75.0 and now > self._high_hold_until:
            self._scale_1g = False
        ticks = SCALE_1000 if self._scale_1g else SCALE_100
        self._target_frac = _value_to_fraction(mbps, ticks)

        if (
            abs(self._target_frac - self._display_frac) > 0.0005
            or abs(self._target_mbps - self._display_mbps) > 0.005
            or prev_dir != direction
        ):
            self._ensure_animating()
            self.queue_draw()

    def reset_scale(self):
        self._scale_1g = False
        self._high_hold_until = 0.0

    def _on_frame(self, _widget, clock):
        frame_us = clock.get_frame_time()
        if self._last_tick_us is None:
            dt = 1.0 / 60.0
        else:
            dt = max(0.001, min(0.08, (frame_us - self._last_tick_us) / 1_000_000.0))
        self._last_tick_us = frame_us

        alpha_frac = 1.0 - math.exp(-10.5 * dt)
        alpha_val = 1.0 - math.exp(-13.0 * dt)

        diff_f = abs(self._target_frac - self._display_frac)
        diff_v = abs(self._target_mbps - self._display_mbps)
        if diff_f > 0.0005 or diff_v > 0.005:
            self._display_frac += (self._target_frac - self._display_frac) * alpha_frac
            self._display_mbps += (self._target_mbps - self._display_mbps) * alpha_val
            self.queue_draw()
            return True

        self._display_frac = self._target_frac
        self._display_mbps = self._target_mbps
        self.queue_draw()
        self._tick_id = None
        return False

    def _draw_text(self, cr, x, y, text, font_desc_str, rgba, align_center=True):
        desc = self._font_cache.get(font_desc_str)
        if desc is None:
            desc = Pango.FontDescription.from_string(font_desc_str)
            self._font_cache[font_desc_str] = desc
        layout = PangoCairo.create_layout(cr)
        layout.set_font_description(desc)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_font_features_new("tnum 1"))
        layout.set_attributes(attrs)
        layout.set_text(text, -1)
        pw, ph = layout.get_pixel_size()
        cr.save()
        cr.new_path()
        cr.set_source_rgba(*rgba)
        if align_center:
            cr.move_to(x - pw / 2.0, y - ph / 2.0)
        else:
            cr.move_to(x, y)
        PangoCairo.show_layout(cr, layout)
        cr.new_path()
        cr.restore()
        return pw, ph

    def _paint_gradient_arc(self, cr, cx, cy, radius, arc_w, start_rad, end_rad, full_sweep, stops, alpha):
        """Render a smooth seamless gradient arc using an intermediate Cairo group."""
        if end_rad <= start_rad:
            return
        steps = 120
        span = end_rad - start_rad
        cr.save()
        cr.push_group()
        cr.set_line_width(arc_w)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        for i in range(steps):
            a0 = start_rad + span * (i / steps)
            a1 = start_rad + span * ((i + 1) / steps) + 0.004
            if a1 > end_rad:
                a1 = end_rad
            t = ((a0 + a1) * 0.5 - start_rad) / max(1e-6, full_sweep)
            r, g, b = _lerp_color(stops, t)
            cr.new_path()
            cr.set_source_rgba(r, g, b, 1.0)
            cr.arc(cx, cy, radius, a0, a1)
            cr.stroke()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)
        cr.restore()

    def _on_draw(self, _widget, cr):
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        cx = w / 2.0
        cy = h * 0.525
        outer_r = min(w * 0.36, h * 0.48)
        arc_w = 20.0
        inner_r = outer_r - arc_w / 2.0

        ticks = SCALE_1000 if self._scale_1g else SCALE_100
        stops = UL_GRADIENT if self._direction == "up" else DL_GRADIENT
        accent = (0.65, 0.55, 0.98) if self._direction == "up" else (0.40, 0.94, 0.91)

        start_rad = math.radians(self.START_DEG)
        end_rad = math.radians(self.END_DEG)
        sweep_rad = end_rad - start_rad
        active_frac = max(0.0, min(1.0, self._display_frac))
        needle_rad = start_rad + sweep_rad * active_frac

        # 1. Inner dial dark radial background
        dial_grad = cairo.RadialGradient(cx, cy, 4, cx, cy, inner_r)
        dial_grad.add_color_stop_rgba(0.0, 0.125, 0.160, 0.235, 0.98)
        dial_grad.add_color_stop_rgba(0.68, 0.088, 0.112, 0.168, 0.98)
        dial_grad.add_color_stop_rgba(1.0, 0.058, 0.075, 0.115, 0.98)
        cr.save()
        cr.new_path()
        cr.arc(cx, cy, inner_r + 1.0, 0, 2 * math.pi)
        cr.set_source(dial_grad)
        cr.fill()
        cr.restore()

        # Subtle glowing aura inside rim behind active sweep
        if active_frac > 0.005:
            cr.save()
            cr.new_path()
            glow_grad = cairo.RadialGradient(cx, cy, inner_r * 0.45, cx, cy, inner_r)
            glow_grad.add_color_stop_rgba(0.0, accent[0], accent[1], accent[2], 0.0)
            glow_grad.add_color_stop_rgba(1.0, accent[0], accent[1], accent[2], 0.11)
            cr.move_to(cx, cy)
            cr.arc(cx, cy, inner_r, start_rad, needle_rad)
            cr.close_path()
            cr.set_source(glow_grad)
            cr.fill()
            cr.restore()

        # 2. Background track + seamless gradient arcs (no segment seam banding)
        cr.save()
        cr.new_path()
        cr.set_line_width(arc_w)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.055)
        cr.arc(cx, cy, outer_r, start_rad, end_rad)
        cr.stroke()
        cr.restore()

        self._paint_gradient_arc(cr, cx, cy, outer_r, arc_w, start_rad, end_rad, sweep_rad, stops, 0.22)
        if active_frac > 0.003:
            self._paint_gradient_arc(cr, cx, cy, outer_r, arc_w + 8.0, start_rad, needle_rad, sweep_rad, stops, 0.13)
            self._paint_gradient_arc(cr, cx, cy, outer_r, arc_w, start_rad, needle_rad, sweep_rad, stops, 0.96)

        # 3. Tapered glowing needle (drawn before tick labels so 0/100 stay crisp)
        cr.save()
        cr.new_path()
        cr.translate(cx, cy)
        cr.rotate(needle_rad)
        r_start = 16.0
        r_tip = inner_r + 1.0
        half_base = 6.5
        half_tip = 1.4

        needle_grad = cairo.LinearGradient(r_start, 0, r_tip, 0)
        needle_grad.add_color_stop_rgba(0.0, 0.75, 0.84, 0.96, 0.0)
        needle_grad.add_color_stop_rgba(0.42, 0.84, 0.90, 0.98, 0.42)
        needle_grad.add_color_stop_rgba(1.0, 0.98, 0.99, 1.00, 0.98)

        cr.move_to(r_start, -half_base)
        cr.line_to(r_tip, -half_tip)
        cr.arc(r_tip, 0, half_tip, -math.pi / 2, math.pi / 2)
        cr.line_to(r_start, half_base)
        cr.close_path()
        cr.set_source(needle_grad)
        cr.fill()
        cr.restore()

        # 4. Tick numbers along inner rim (on top of needle)
        n_seg = len(ticks) - 1
        tick_r = inner_r - 20.0
        for idx, val in enumerate(ticks):
            t = idx / n_seg
            ang = start_rad + sweep_rad * t
            tx = cx + math.cos(ang) * tick_r
            ty = cy + math.sin(ang) * tick_r
            lit = t <= active_frac + 0.02
            rgba = (0.96, 0.98, 1.0, 0.98) if lit else (0.76, 0.81, 0.91, 0.72)
            self._draw_text(cr, tx, ty, str(val), "Noto Sans Bold 10.5", rgba)

        if self._scale_1g:
            self._draw_text(
                cr, cx + outer_r + 18, cy - outer_r + 10,
                "1G SCALE", "JetBrainsMono Nerd Font Bold 8.5",
                (accent[0], accent[1], accent[2], 0.80),
            )

        # 5. Big center numeric readout
        self._draw_text(
            cr, cx, cy + 56.0,
            f"{self._display_mbps:.2f}", "Noto Sans Light 33",
            (0.97, 0.98, 1.00, 0.98),
        )

        # 6. Circular arrow badge + "Mbps"
        badge_y = cy + 92.0
        badge_r = 8.0
        badge_x = cx - 26.0
        cr.save()
        cr.new_path()
        cr.set_line_width(1.6)
        cr.set_source_rgba(accent[0], accent[1], accent[2], 0.95)
        cr.arc(badge_x, badge_y, badge_r, 0, 2 * math.pi)
        cr.stroke()

        cr.new_path()
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        if self._direction == "up":
            cr.move_to(badge_x, badge_y + 3.5)
            cr.line_to(badge_x, badge_y - 3.5)
            cr.move_to(badge_x - 3.0, badge_y - 0.5)
            cr.line_to(badge_x, badge_y - 3.5)
            cr.line_to(badge_x + 3.0, badge_y - 0.5)
        else:
            cr.move_to(badge_x, badge_y - 3.5)
            cr.line_to(badge_x, badge_y + 3.5)
            cr.move_to(badge_x - 3.0, badge_y + 0.5)
            cr.line_to(badge_x, badge_y + 3.5)
            cr.line_to(badge_x + 3.0, badge_y + 0.5)
        cr.stroke()
        cr.restore()

        self._draw_text(
            cr, cx + 12.0, badge_y,
            "Mbps", "Noto Sans SemiBold 11.5",
            (0.55, 0.61, 0.73, 0.92),
        )
        return False


class TrafficSparkline(Gtk.DrawingArea):
    """Rolling live download/upload area sparkline."""

    def __init__(self, max_points=60):
        super().__init__()
        self.set_size_request(440, 54)
        self._dl = collections.deque([0.0] * max_points, maxlen=max_points)
        self._ul = collections.deque([0.0] * max_points, maxlen=max_points)
        self.connect("draw", self._on_draw)

    def push(self, dl_mbps, ul_mbps):
        self._dl.append(max(0.0, dl_mbps))
        self._ul.append(max(0.0, ul_mbps))
        self.queue_draw()

    def clear(self):
        n = self._dl.maxlen
        self._dl = collections.deque([0.0] * n, maxlen=n)
        self._ul = collections.deque([0.0] * n, maxlen=n)
        self.queue_draw()

    def _draw_series(self, cr, data, w, h, max_val, line_rgba, fill_top_rgba):
        n = len(data)
        if n < 2:
            return
        pad_top = 4.0
        pad_bot = 3.0
        usable_h = max(4.0, h - pad_top - pad_bot)
        dx = w / (n - 1)

        pts = [(i * dx, h - pad_bot - (min(v, max_val) / max_val) * usable_h) for i, v in enumerate(data)]

        cr.save()
        cr.new_path()
        grad = cairo.LinearGradient(0, pad_top, 0, h)
        grad.add_color_stop_rgba(0.0, *fill_top_rgba)
        grad.add_color_stop_rgba(1.0, fill_top_rgba[0], fill_top_rgba[1], fill_top_rgba[2], 0.0)
        cr.move_to(pts[0][0], h)
        cr.line_to(*pts[0])
        for i in range(1, len(pts)):
            mx = (pts[i - 1][0] + pts[i][0]) * 0.5
            cr.curve_to(mx, pts[i - 1][1], mx, pts[i][1], pts[i][0], pts[i][1])
        cr.line_to(pts[-1][0], h)
        cr.close_path()
        cr.set_source(grad)
        cr.fill()
        cr.restore()

        cr.save()
        cr.new_path()
        cr.set_line_width(1.7)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_source_rgba(*line_rgba)
        cr.move_to(*pts[0])
        for i in range(1, len(pts)):
            mx = (pts[i - 1][0] + pts[i][0]) * 0.5
            cr.curve_to(mx, pts[i - 1][1], mx, pts[i][1], pts[i][0], pts[i][1])
        cr.stroke()
        cr.restore()

    def _on_draw(self, _widget, cr):
        w = self.get_allocated_width()
        h = self.get_allocated_height()

        cr.save()
        cr.new_path()
        cr.set_line_width(1.0)
        cr.set_dash([3.0, 4.0])
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.07)
        cr.move_to(0, h * 0.5)
        cr.line_to(w, h * 0.5)
        cr.stroke()
        cr.restore()

        peak = max(1.0, max(self._dl), max(self._ul))
        self._draw_series(cr, self._ul, w, h, peak, (0.65, 0.71, 0.99, 0.78), (0.65, 0.71, 0.99, 0.16))
        self._draw_series(cr, self._dl, w, h, peak, (0.40, 0.94, 0.91, 0.95), (0.40, 0.94, 0.91, 0.24))
        return False


class NetspeedPopup(Gtk.Window):
    def __init__(self, on_closed, auto_test=False):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_closed = on_closed
        self._closed = False
        self._mode = "test" if auto_test else "live"
        self._test_running = False
        self._test_stop = threading.Event()
        self._active_streams_lock = threading.Lock()
        self._active_streams = set()
        self._ping_busy = False

        self._iface = None
        self._kind = None
        self._prev_rx = 0
        self._prev_tx = 0
        self._prev_t = time.monotonic()
        self._sess_rx_start = 0
        self._sess_tx_start = 0
        self._peak_dl = 0.0
        self._peak_ul = 0.0
        self._ping_ms = None
        self._meta_tick = 0
        self._ping_tick = 0

        self.get_style_context().add_class("wifi-popup")
        self.set_decorated(False)
        self.set_resizable(False)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_app_paintable(True)

        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "wifi-popup")
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_exclusive_zone(self, -1)
        for edge in (
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.BOTTOM,
            GtkLayerShell.Edge.LEFT,
        ):
            GtkLayerShell.set_anchor(self, edge, True)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_outside_click)
        self.connect("key-press-event", self._on_key_press)
        self.connect("delete-event", lambda *_: (self.close_popup(), True)[1])
        self.connect("realize", self._load_css)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.get_style_context().add_class("wifi-popup-panel")
        self._root.get_style_context().add_class("netspeed-panel")
        self._root.set_halign(Gtk.Align.CENTER)
        self._root.set_valign(Gtk.Align.CENTER)
        self.add(self._root)

        self._build_ui()
        self._sample_live()
        # 500ms sampling keeps CPU minimal while staying live & responsive
        self._sample_timer_id = GLib.timeout_add(500, self._on_live_tick)

        if auto_test:
            GLib.timeout_add(80, self._start_auto_test_once)

    def _start_auto_test_once(self):
        if not self._closed:
            self._start_speed_test()
        return False

    def _load_css(self, *_):
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(CSS_PATH)
            Gtk.StyleContext.add_provider_for_screen(
                Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        except GLib.Error:
            pass

    def _label(self, text, *classes, xalign=0.0):
        lbl = Gtk.Label(label=text)
        lbl.set_xalign(xalign)
        for c in classes:
            lbl.get_style_context().add_class(c)
        return lbl

    def _build_ui(self):
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        head.get_style_context().add_class("ns-header")

        self._conn_icon = self._label("\U000F0525", "ns-conn-icon")
        head.pack_start(self._conn_icon, False, False, 0)

        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self._title_lbl = self._label("Detecting network…", "ns-title")
        self._sub_lbl = self._label("—", "ns-subtitle")
        titles.pack_start(self._title_lbl, False, False, 0)
        titles.pack_start(self._sub_lbl, False, False, 0)
        head.pack_start(titles, True, True, 0)

        # Pack close button FIRST on the right so it sits at the far-right edge
        close_btn = Gtk.Button(label="\U000F0156")  # 󰅖
        close_btn.get_style_context().add_class("ns-icon-btn")
        close_btn.connect("clicked", lambda *_: self.close_popup())
        head.pack_end(close_btn, False, False, 0)

        pill = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        pill.get_style_context().add_class("ns-mode-pill")
        self._btn_live = Gtk.Button(label="Live")
        self._btn_live.get_style_context().add_class("ns-mode-btn")
        self._btn_live.connect("clicked", lambda *_: self._set_mode("live"))
        self._btn_test = Gtk.Button(label="Speed Test")
        self._btn_test.get_style_context().add_class("ns-mode-btn")
        self._btn_test.connect("clicked", lambda *_: self._set_mode("test"))
        pill.pack_start(self._btn_live, False, False, 0)
        pill.pack_start(self._btn_test, False, False, 0)
        head.pack_end(pill, False, False, 4)

        self._root.pack_start(head, False, False, 0)

        sep = Gtk.Box()
        sep.get_style_context().add_class("ns-separator")
        self._root.pack_start(sep, False, False, 0)

        self._gauge = SpeedometerGauge()
        self._root.pack_start(self._gauge, False, False, 0)

        spark_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        spark_card.get_style_context().add_class("ns-spark-card")
        spark_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        spark_top.pack_start(self._label("LIVE TRAFFIC (↓ CYAN  ↑ INDIGO)", "ns-spark-title"), True, True, 0)
        self._spark_peak_lbl = self._label("peak 0.00 Mbps", "ns-spark-peak", xalign=1.0)
        spark_top.pack_end(self._spark_peak_lbl, False, False, 0)
        spark_card.pack_start(spark_top, False, False, 0)
        self._spark = TrafficSparkline()
        spark_card.pack_start(self._spark, False, False, 0)
        self._root.pack_start(spark_card, False, False, 0)

        grid = Gtk.Grid()
        grid.set_column_spacing(8)
        grid.set_column_homogeneous(True)

        self._dl_val, self._dl_sub, c1 = self._stat_card("↓ DOWNLOAD", "0.00 Mbps", "0.00 MB/s", "dl")
        self._ul_val, self._ul_sub, c2 = self._stat_card("↑ UPLOAD", "0.00 Mbps", "0.00 MB/s", "ul")
        self._pk_val, self._pk_sub, c3 = self._stat_card("󰓅 PEAK", "0.00 Mbps", "↑ 0.00 Mbps")
        self._pg_val, self._pg_sub, c4 = self._stat_card("󰇚 PING / DATA", "— ms", "↓ 0 B · ↑ 0 B", "ping")

        grid.attach(c1, 0, 0, 1, 1)
        grid.attach(c2, 1, 0, 1, 1)
        grid.attach(c3, 2, 0, 1, 1)
        grid.attach(c4, 3, 0, 1, 1)
        self._root.pack_start(grid, False, False, 0)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        foot.get_style_context().add_class("ns-footer")
        self._status_lbl = self._label("Live interface monitor · 500ms", "ns-status")
        foot.pack_start(self._status_lbl, True, True, 0)

        self._action_btn = Gtk.Button(label="\U000F140B  Run Speed Test")  # 󱐋
        self._action_btn.get_style_context().add_class("ns-action-btn")
        self._action_btn.connect("clicked", self._on_action_clicked)
        foot.pack_end(self._action_btn, False, False, 0)
        self._root.pack_start(foot, False, False, 0)

        hint = self._label("Space speed test   M live/test   R reset stats   Esc close", "ns-hint", xalign=0.5)
        self._root.pack_start(hint, False, False, 0)

        self._sync_mode_buttons()

    def _stat_card(self, title, val, sub, val_class=None):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        card.get_style_context().add_class("ns-stat-card")
        card.pack_start(self._label(title, "ns-stat-label"), False, False, 0)
        v_lbl = self._label(val, "ns-stat-value")
        if val_class:
            v_lbl.get_style_context().add_class(val_class)
        s_lbl = self._label(sub, "ns-stat-sub")
        card.pack_start(v_lbl, False, False, 0)
        card.pack_start(s_lbl, False, False, 0)
        return v_lbl, s_lbl, card

    def _sync_mode_buttons(self):
        ctx_l = self._btn_live.get_style_context()
        ctx_t = self._btn_test.get_style_context()
        if self._mode == "live":
            ctx_l.add_class("active")
            ctx_t.remove_class("active")
        else:
            ctx_t.add_class("active")
            ctx_l.remove_class("active")

    def _set_mode(self, mode):
        if mode == "live":
            if self._test_running:
                self._stop_speed_test()
            self._mode = "live"
            self._gauge.reset_scale()
            self._set_status("Live interface monitor · 500ms", None)
            self._sync_action_btn()
        else:
            self._mode = "test"
            if not self._test_running:
                self._start_speed_test()
        self._sync_mode_buttons()

    def _sync_action_btn(self):
        ctx = self._action_btn.get_style_context()
        if self._test_running:
            self._action_btn.set_label("\U000F04DB  Stop Test")  # 󰓛
            ctx.add_class("testing")
        else:
            self._action_btn.set_label("\U000F140B  Run Speed Test")  # 󱐋
            ctx.remove_class("testing")

    def _set_status(self, text, state=None):
        self._status_lbl.set_text(text)
        ctx = self._status_lbl.get_style_context()
        ctx.remove_class("running")
        ctx.remove_class("error")
        if state:
            ctx.add_class(state)

    def _on_action_clicked(self, *_):
        if self._test_running:
            self._stop_speed_test()
        else:
            self._start_speed_test()

    # ---- live network sampling ---------------------------------------------
    def _on_live_tick(self):
        if self._closed:
            return False
        self._sample_live()
        return True

    def _sample_live(self):
        iface, kind = _active_iface()
        now = time.monotonic()

        if not iface:
            self._iface = None
            self._conn_icon.set_text("\U000F092E")
            self._conn_icon.get_style_context().add_class("offline")
            self._title_lbl.set_text("No Active Network")
            self._sub_lbl.set_text("Connect Wi-Fi or wired Ethernet")
            if self._mode == "live" and not self._test_running:
                self._gauge.set_reading(0.0, "down")
                self._dl_val.set_text("0.00 Mbps")
                self._dl_sub.set_text("0.00 MB/s")
                self._ul_val.set_text("0.00 Mbps")
                self._ul_sub.set_text("0.00 MB/s")
            return

        rx_now = _read_int(f"/sys/class/net/{iface}/statistics/rx_bytes")
        tx_now = _read_int(f"/sys/class/net/{iface}/statistics/tx_bytes")

        if iface != self._iface or kind != self._kind:
            self._iface = iface
            self._kind = kind
            self._prev_rx = rx_now
            self._prev_tx = tx_now
            self._prev_t = now
            self._sess_rx_start = rx_now
            self._sess_tx_start = tx_now
            self._meta_tick = 0
            self._ping_tick = 0
            self._refresh_meta(iface, kind)
            self._trigger_ping()
            dl_mbps = 0.0
            ul_mbps = 0.0
        else:
            dt = max(0.05, now - self._prev_t)
            dl_mbps = max(0, rx_now - self._prev_rx) * 8.0 / dt / 1_000_000.0
            ul_mbps = max(0, tx_now - self._prev_tx) * 8.0 / dt / 1_000_000.0
            self._prev_rx = rx_now
            self._prev_tx = tx_now
            self._prev_t = now

            self._meta_tick += 1
            if self._meta_tick >= 12:  # every ~6s
                self._meta_tick = 0
                self._refresh_meta(iface, kind)

            self._ping_tick += 1
            if self._ping_tick >= 10 and not self._test_running:  # every ~5s
                self._ping_tick = 0
                self._trigger_ping()

        if dl_mbps > self._peak_dl:
            self._peak_dl = dl_mbps
        if ul_mbps > self._peak_ul:
            self._peak_ul = ul_mbps

        self._spark.push(dl_mbps, ul_mbps)
        self._spark_peak_lbl.set_text(f"peak {_fmt_mbps(max(self._peak_dl, self._peak_ul))}")

        sess_rx = max(0, rx_now - self._sess_rx_start)
        sess_tx = max(0, tx_now - self._sess_tx_start)
        if not self._test_running:
            ping_txt = f"{self._ping_ms:.0f} ms" if self._ping_ms is not None else "— ms"
            self._pg_val.set_text(ping_txt)
            self._pg_sub.set_text(f"↓{_fmt_bytes(sess_rx)} ↑{_fmt_bytes(sess_tx)}")

        if self._mode == "live" and not self._test_running:
            if ul_mbps > dl_mbps * 1.35 and ul_mbps > 0.5:
                self._gauge.set_reading(ul_mbps, "up")
            else:
                self._gauge.set_reading(dl_mbps, "down")
            self._dl_val.set_text(_fmt_mbps(dl_mbps))
            self._dl_sub.set_text(f"{dl_mbps / 8.0:.2f} MB/s")
            self._ul_val.set_text(_fmt_mbps(ul_mbps))
            self._ul_sub.set_text(f"{ul_mbps / 8.0:.2f} MB/s")
            self._pk_val.set_text(_fmt_mbps(self._peak_dl))
            self._pk_sub.set_text(f"↑ {_fmt_mbps(self._peak_ul)}")

    def _refresh_meta(self, iface, kind):
        self._conn_icon.get_style_context().remove_class("offline")
        if kind == "wifi":
            self._conn_icon.set_text("\U000F0928")
            ssid = _wifi_ssid(iface)
            self._title_lbl.set_text(f"Wi-Fi · {ssid}" if ssid else f"Wi-Fi · {iface}")
        else:
            self._conn_icon.set_text("\U000F0200")
            self._title_lbl.set_text(f"Wired · {iface}")
        ip = _iface_ipv4(iface) or "no IP"
        link = _link_speed_label(iface, kind)
        self._sub_lbl.set_text(f"{iface} · {ip} · {link}")

    def _trigger_ping(self):
        if self._ping_busy:
            return
        self._ping_busy = True

        def work():
            ms = None
            try:
                t0 = time.monotonic()
                sock = socket.create_connection(("1.1.1.1", 443), timeout=1.2)
                ms = (time.monotonic() - t0) * 1000.0
                sock.close()
            except OSError:
                pass

            def done():
                self._ping_busy = False
                if ms is not None and not self._closed:
                    self._ping_ms = ms
                return False

            GLib.idle_add(done)

        threading.Thread(target=work, daemon=True).start()

    def _reset_stats(self):
        self._peak_dl = 0.0
        self._peak_ul = 0.0
        self._spark.clear()
        if self._iface:
            self._sess_rx_start = _read_int(f"/sys/class/net/{self._iface}/statistics/rx_bytes")
            self._sess_tx_start = _read_int(f"/sys/class/net/{self._iface}/statistics/tx_bytes")
        self._pk_val.set_text("0.00 Mbps")
        self._pk_sub.set_text("↑ 0.00 Mbps")
        self._set_status("Session stats reset", None)

    # ---- real speed test engine --------------------------------------------
    def _start_speed_test(self):
        if not self._iface:
            self._set_status("Cannot run speed test while offline", "error")
            return
        self._mode = "test"
        self._sync_mode_buttons()
        self._test_running = True
        self._test_stop.clear()
        self._gauge.reset_scale()
        self._gauge.set_reading(0.0, "down")
        self._dl_val.set_text("…")
        self._dl_sub.set_text("testing")
        self._ul_val.set_text("—")
        self._ul_sub.set_text("queued")
        self._sync_action_btn()
        self._set_status("Measuring latency…", "running")
        threading.Thread(target=self._run_speed_test_worker, daemon=True).start()

    def _abort_active_streams(self):
        with self._active_streams_lock:
            streams = list(self._active_streams)
            self._active_streams.clear()
        for s in streams:
            try:
                s.close()
            except Exception:
                pass

    def _stop_speed_test(self):
        self._test_stop.set()
        self._abort_active_streams()
        self._test_running = False
        self._sync_action_btn()
        self._set_status("Speed test stopped", None)

    def _run_speed_test_worker(self):
        stop = self._test_stop

        def ui(fn, *args):
            if not self._closed and not stop.is_set():
                GLib.idle_add(lambda: (fn(*args), False)[1])

        rtts = []
        for _ in range(6):
            if stop.is_set():
                return
            try:
                t0 = time.monotonic()
                s = socket.create_connection(("speed.cloudflare.com", 443), timeout=2.0)
                rtts.append((time.monotonic() - t0) * 1000.0)
                s.close()
            except OSError:
                pass
            time.sleep(0.06)

        if not rtts:
            ui(self._finish_test_error, "Network unreachable (speed.cloudflare.com)")
            return

        avg_ping = min(rtts)
        jitter = max(rtts) - min(rtts) if len(rtts) > 1 else 0.0
        ui(self._on_ping_done, avg_ping, jitter)

        ui(self._set_status, "Testing download speed…", "running")
        dl_mbps, dl_err = self._measure_download(stop, duration_s=6.5, workers=3, ui=ui)
        if stop.is_set():
            return
        if dl_mbps is None:
            ui(self._finish_test_error, f"Download test failed ({dl_err or 'no response'})")
            return
        ui(self._on_dl_done, dl_mbps)

        ui(self._set_status, "Testing upload speed…", "running")
        ul_mbps = self._measure_upload(stop, duration_s=5.0, workers=2, ui=ui)
        if stop.is_set():
            return
        ui(self._on_ul_done, dl_mbps, ul_mbps or 0.0, avg_ping)

    def _measure_download(self, stop, duration_s, workers, ui):
        ctx = ssl.create_default_context()
        lock = threading.Lock()
        total_bytes = [0]
        last_err = [""]
        dl_urls = [
            "https://speed.cloudflare.com/__down?bytes=5000000",
            "https://sin.download.datapacket.com/100mb.bin",
            "https://proof.ovh.net/files/100Mb.dat",
            "https://lon.download.datapacket.com/100mb.bin",
        ]
        t_start = time.monotonic()
        t_end = t_start + duration_s

        def worker(worker_id):
            idx = 0
            fails = 0
            while not stop.is_set() and time.monotonic() < t_end and fails < len(dl_urls) * 2:
                url = dl_urls[idx % len(dl_urls)]
                try:
                    req = urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)",
                            "Cache-Control": "no-cache",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=5.0, context=ctx) as resp:
                        with self._active_streams_lock:
                            self._active_streams.add(resp)
                        try:
                            got_any = False
                            while not stop.is_set() and time.monotonic() < t_end:
                                chunk = resp.read(65536)
                                if not chunk:
                                    break
                                got_any = True
                                with lock:
                                    total_bytes[0] += len(chunk)
                            if got_any:
                                fails = 0
                        finally:
                            with self._active_streams_lock:
                                self._active_streams.discard(resp)
                except (urllib.error.URLError, OSError, TimeoutError) as e:
                    with lock:
                        last_err[0] = str(getattr(e, "code", "") or type(e).__name__)
                    fails += 1
                    idx += 1
                    time.sleep(0.15)

        threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(workers)]
        for th in threads:
            th.start()

        prev_b = 0
        prev_t = t_start
        ema = 0.0
        samples = []

        while not stop.is_set() and time.monotonic() < t_end:
            time.sleep(0.14)
            now = time.monotonic()
            with lock:
                cur_b = total_bytes[0]
            dt = max(0.02, now - prev_t)
            inst = max(0, cur_b - prev_b) * 8.0 / dt / 1_000_000.0
            prev_b = cur_b
            prev_t = now
            ema = inst if ema == 0.0 else (ema * 0.65 + inst * 0.35)
            if now - t_start > 0.6 and inst > 0:
                samples.append(inst)
            ui(self._update_test_gauge, ema, "down")

        for th in threads:
            th.join(timeout=0.5)

        if total_bytes[0] == 0:
            return None, last_err[0]
        if samples:
            samples.sort()
            cut = max(0, len(samples) // 5)
            trimmed = samples[cut:]
            return sum(trimmed) / len(trimmed), None
        return total_bytes[0] * 8.0 / max(0.1, duration_s) / 1_000_000.0, None

    def _measure_upload(self, stop, duration_s, workers, ui):
        ctx = ssl.create_default_context()
        lock = threading.Lock()
        total_bytes = [0]
        payload = b"\x55" * 512_000
        t_start = time.monotonic()
        t_end = t_start + duration_s

        def worker():
            url = "https://speed.cloudflare.com/__up"
            while not stop.is_set() and time.monotonic() < t_end:
                try:
                    req = urllib.request.Request(
                        url,
                        data=payload,
                        method="POST",
                        headers={
                            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64)",
                            "Content-Type": "application/octet-stream",
                        },
                    )
                    with urllib.request.urlopen(req, timeout=5.0, context=ctx) as resp:
                        resp.read(256)
                    with lock:
                        total_bytes[0] += len(payload)
                except (urllib.error.URLError, OSError, TimeoutError):
                    time.sleep(0.2)

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
        for th in threads:
            th.start()

        prev_b = 0
        prev_t = t_start
        ema = 0.0
        samples = []

        while not stop.is_set() and time.monotonic() < t_end:
            time.sleep(0.14)
            now = time.monotonic()
            with lock:
                cur_b = total_bytes[0]
            dt = max(0.02, now - prev_t)
            inst = max(0, cur_b - prev_b) * 8.0 / dt / 1_000_000.0
            prev_b = cur_b
            prev_t = now
            ema = inst if ema == 0.0 else (ema * 0.65 + inst * 0.35)
            if now - t_start > 0.5 and inst > 0:
                samples.append(inst)
            ui(self._update_test_gauge, ema, "up")

        for th in threads:
            th.join(timeout=0.5)

        if samples:
            samples.sort()
            cut = max(0, len(samples) // 5)
            trimmed = samples[cut:]
            return sum(trimmed) / len(trimmed)
        return total_bytes[0] * 8.0 / max(0.1, duration_s) / 1_000_000.0

    def _on_ping_done(self, ping_ms, jitter_ms):
        self._ping_ms = ping_ms
        self._pg_val.set_text(f"{ping_ms:.0f} ms")
        self._pg_sub.set_text(f"jitter {jitter_ms:.1f} ms")

    def _update_test_gauge(self, mbps, direction):
        if self._mode != "test" or not self._test_running:
            return
        self._gauge.set_reading(mbps, direction)
        if direction == "down":
            self._dl_val.set_text(_fmt_mbps(mbps))
            self._dl_sub.set_text(f"{mbps / 8.0:.2f} MB/s")
            if mbps > self._peak_dl:
                self._peak_dl = mbps
        else:
            self._ul_val.set_text(_fmt_mbps(mbps))
            self._ul_sub.set_text(f"{mbps / 8.0:.2f} MB/s")
            if mbps > self._peak_ul:
                self._peak_ul = mbps
        self._pk_val.set_text(_fmt_mbps(self._peak_dl))
        self._pk_sub.set_text(f"↑ {_fmt_mbps(self._peak_ul)}")

    def _on_dl_done(self, dl_mbps):
        self._dl_val.set_text(_fmt_mbps(dl_mbps))
        self._dl_sub.set_text(f"{dl_mbps / 8.0:.2f} MB/s")
        self._ul_val.set_text("…")
        self._ul_sub.set_text("testing")

    def _on_ul_done(self, dl_mbps, ul_mbps, ping_ms):
        self._test_running = False
        self._sync_action_btn()
        self._ul_val.set_text(_fmt_mbps(ul_mbps))
        self._ul_sub.set_text(f"{ul_mbps / 8.0:.2f} MB/s")
        self._gauge.set_reading(dl_mbps, "down")
        self._set_status(
            f"Complete · ↓ {_fmt_mbps(dl_mbps)} · ↑ {_fmt_mbps(ul_mbps)} · {ping_ms:.0f} ms",
            None,
        )

    def _finish_test_error(self, msg):
        self._test_running = False
        self._sync_action_btn()
        self._set_status(msg, "error")

    # ---- window lifecycle / events -----------------------------------------
    def show_animated(self):
        animations._ensure_transparent(self, self._root)
        self.show_all()
        animations.fade_slide_in(self, self._root, 12, slide_px=12, duration_ms=150)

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

    def _on_key_press(self, _w, event):
        k = event.keyval
        if k == Gdk.KEY_Escape:
            self.close_popup()
            return True
        if k in (Gdk.KEY_space, Gdk.KEY_t, Gdk.KEY_T):
            self._on_action_clicked()
            return True
        if k in (Gdk.KEY_m, Gdk.KEY_M):
            self._set_mode("test" if self._mode == "live" else "live")
            return True
        if k in (Gdk.KEY_r, Gdk.KEY_R):
            self._reset_stats()
            return True
        return False

    def close_popup(self):
        if self._closed:
            return False
        self._closed = True
        self._test_stop.set()
        self._abort_active_streams()
        self._gauge.stop()
        if getattr(self, "_sample_timer_id", None):
            GLib.source_remove(self._sample_timer_id)
            self._sample_timer_id = None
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

    lock_fd = os.open(LOCK_PATH, os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return

    with open(PID_PATH, "w") as f:
        f.write(str(os.getpid()))

    def quit_app():
        for p in (PID_PATH, LOCK_PATH):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)
        except OSError:
            pass
        os._exit(0)  # Cold on-demand exit: 0 MB RAM / 0% CPU when closed

    auto_test = "--test" in sys.argv
    popup = NetspeedPopup(on_closed=quit_app, auto_test=auto_test)

    def _on_sigusr1():
        popup.close_popup()
        return GLib.SOURCE_REMOVE

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, _on_sigusr1)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, _on_sigusr1)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, _on_sigusr1)
    popup.show_animated()
    Gtk.main()


if __name__ == "__main__":
    main()
