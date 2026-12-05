"""
Manual fade+slide-in and Waybar-button anchoring (GTK3 has no implicit show
transitions). Driven by the widget's frame clock, so it is paced by the
display, with quintic ease-out.
"""
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib

_SCRIPTS_DIR = os.path.expanduser("~/.config/sway/waybar/scripts")


def _ease_out(t):
    return 1 - (1 - t) ** 5


def _ensure_transparent(window, panel=None):
    """Clear the root layer-shell window to alpha=0 and realize CSS before mapping."""
    from gi.repository import Gdk, Gtk

    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)

    if not getattr(window, "_au_clear_hook", False):
        window._au_clear_hook = True
        import cairo

        def _clear(_w, cr):
            cr.save()
            cr.set_operator(cairo.OPERATOR_CLEAR)
            cr.paint()
            cr.restore()
            return False

        window.connect("draw", _clear)
    window.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0, 0, 0, 0))
    window.set_opacity(1.0)
    if panel is not None:
        panel.set_opacity(0.0)
    if not window.get_realized():
        window.realize()


def fade_slide_in(window, panel, target_top_margin, slide_px=14, duration_ms=180):
    """Animate window opacity 0->1 and the panel widget's own top margin
    (target - slide_px)->target over duration_ms."""
    start_time = GLib.get_monotonic_time()
    duration_us = duration_ms * 1000
    start_margin = target_top_margin - slide_px

    window.set_opacity(1.0)
    panel.set_opacity(0.0)
    panel.set_margin_top(start_margin)

    done = []

    def _apply(t):
        eased = _ease_out(t)
        panel.set_opacity(eased)
        panel.set_margin_top(round(start_margin + (target_top_margin - start_margin) * eased))
        if t >= 1.0:
            done.append(True)

    def _frame(_widget, _clock):
        if done:
            return False
        _apply(min(1.0, (GLib.get_monotonic_time() - start_time) / duration_us))
        return not done

    def _ensure_done():           # if no frames arrived, never leave it invisible
        if not done:
            _apply(1.0)
        return False

    # one update per displayed frame (vsync), at 60 and at 144 Hz alike
    panel.add_tick_callback(_frame)
    GLib.timeout_add(duration_ms + 120, _ensure_done)


def _screen_width(window):
    from gi.repository import Gdk

    w = window.get_allocated_width()
    if w > 1:
        return w
    disp = Gdk.Display.get_default()
    mon = disp.get_monitor(0) if disp else None
    return mon.get_geometry().width if mon else 1920


def _button_x(screen_w, anchor_key=None):
    try:
        if _SCRIPTS_DIR not in sys.path:
            sys.path.insert(0, _SCRIPTS_DIR)
        import bar_anchor
        btn_key = bar_anchor.resolve_button_key(anchor_key=anchor_key)
        return bar_anchor.button_center_x(btn_key, screen_w)
    except Exception:
        return None


def show_at_pointer(window, panel, bar_height, fallback_gap, slide_px=14, duration_ms=190, edge=10, anchor_key=None):
    """Show a full-screen popup with its panel centred under the Waybar button.

    Uses the Waybar button's actual layout position (not the pointer/cursor
    coordinates) so clicking anywhere on a button or moving the mouse never
    shifts the popup.
    """
    from gi.repository import GtkLayerShell

    # Ignore waybar's exclusive zone: otherwise sway starts this full-screen
    # surface *below* the bar and bar_height gets counted twice (~48px gap).
    GtkLayerShell.set_exclusive_zone(window, -1)

    sw = _screen_width(window)
    x = _button_x(sw, anchor_key=anchor_key)

    _ensure_transparent(window, panel)
    if x is not None:
        pw = panel.get_allocated_width()
        if pw <= 1:
            pw = panel.get_preferred_width()[0]
        right = max(edge, min(sw - (x + pw / 2), sw - pw - edge))
        panel.set_margin_end(int(right))
        window._anchor_x = x
    else:
        panel.set_margin_end(fallback_gap)
        window._anchor_x = None

    window.show_all()

    # Re-clamp once allocated width is known in case preferred_width differed
    if x is not None:
        def _sync_after_alloc():
            sw_real = _screen_width(window)
            pw_real = panel.get_allocated_width()
            if pw_real > 1:
                right = max(edge, min(sw_real - (x + pw_real / 2), sw_real - pw_real - edge))
                panel.set_margin_end(int(right))
            return False
        GLib.idle_add(_sync_after_alloc)

    fade_slide_in(window, panel, bar_height, slide_px, duration_ms)
    _timing("placed (button)")


show_at_button = show_at_pointer


def recenter(window, panel, edge=10):
    """Re-centre a button-anchored panel after its content changed width."""
    x = getattr(window, "_anchor_x", None)
    if x is None:
        return
    screen_w = _screen_width(window)
    pw = panel.get_preferred_width()[0]
    panel.set_margin_end(int(max(edge, min(screen_w - (x + pw / 2), screen_w - pw - edge))))


def _timing(what):
    """GRAPHITE_POPUP_TIMING=<file>: append '<epoch> <what>' (latency checks)."""
    import time
    path = os.environ.get("GRAPHITE_POPUP_TIMING")
    if path:
        with open(path, "a") as f:
            f.write(f"{time.time():.4f} {what}\n")
