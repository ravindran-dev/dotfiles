#!/usr/bin/env python3
"""GRAPHITE center popup: current window info + notification center (mako).

Opened from the center Waybar window title (`custom/window`).
Usage:
  notifications_popup.py --toggle-dnd  Toggle mako do-not-disturb mode
  notifications_popup.py --clear       Dismiss all active notifications
  notifications_popup.py --serve       Warm-start FIFO server
  notifications_popup.py               Open/close the popup
"""
import fcntl
import json
import os
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, HERE)
sys.path.insert(0, SCRIPTS)

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
LOCK_PATH = f"{RUN}/notifications-popup.lock"
PID_PATH = f"{RUN}/notifications-popup.pid"
CLEARED_PATH = f"{RUN}/notifications-cleared.json"
OTHER_PIDS = [
    f"{RUN}/{n}-popup.pid"
    for n in ("wifi", "bluetooth", "volume", "calendar", "hotspot", "wallpaper", "media", "ai-usage")
]
CSS_PATH = os.path.join(HERE, "styles.css")

BAR_HEIGHT = 34 + 8 + 6
GAP = 798


def _mako(args):
    try:
        res = subprocess.run(["makoctl"] + args, capture_output=True, text=True, timeout=2)
        return res.returncode == 0, res.stdout
    except Exception:
        return False, ""


def _mako_json(cmd):
    ok, out = _mako([cmd, "-j"])
    if not ok or not out.strip():
        return []
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            data = parsed.get("data") or []
            return data[0] if data and isinstance(data[0], list) else (data if isinstance(data, list) else [])
        if isinstance(parsed, list):
            return parsed[0] if parsed and isinstance(parsed[0], list) else parsed
    except (ValueError, IndexError, TypeError):
        pass
    return []


def _field(item, *keys, default=""):
    for k in keys:
        if k in item and item[k] is not None:
            v = item[k]
            return v.get("data", default) if isinstance(v, dict) else v
    return default


def _is_dnd():
    ok, out = _mako(["mode"])
    return ok and "do-not-disturb" in out.splitlines()


def _mako_instance():
    """Changes when mako restarts (its notification ids start again at 1)."""
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                with open(f"/proc/{p}/stat") as f:
                    stat = f.read()
            except OSError:
                continue
            if "(mako)" in stat:
                return f"{p}:{stat.rsplit(')', 1)[1].split()[19]}"   # pid:start time
    return ""


def _load_cleared():
    try:
        with open(CLEARED_PATH) as f:
            d = json.load(f)
        if d.get("mako") != _mako_instance():
            return set(), 0
        return set(d.get("ids") or []), int(d.get("before_id") or 0)
    except (OSError, ValueError, TypeError):
        return set(), 0


def _save_cleared(ids, before_id):
    try:
        with open(CLEARED_PATH, "w") as f:
            json.dump({"ids": sorted(ids)[-200:], "before_id": before_id, "mako": _mako_instance()}, f)
    except OSError:
        pass


def _focused_window():
    """Return metadata for the currently focused sway window, or None."""
    try:
        tree = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True, timeout=2).stdout)
    except Exception:
        return None

    def walk(node, ws_name=None):
        if node.get("type") == "workspace":
            ws_name = node.get("name")
        if node.get("focused") and node.get("type") in ("con", "floating_con"):
            props = node.get("window_properties") or {}
            app = node.get("app_id") or props.get("class") or props.get("instance") or "Unknown app"
            rect = node.get("rect") or {}
            return {
                "app": app,
                "title": node.get("name") or "",
                "workspace": ws_name,
                "floating": node.get("type") == "floating_con",
                "xwayland": bool(props),
                "pid": node.get("pid"),
                "width": rect.get("width"),
                "height": rect.get("height"),
            }
        for child in node.get("nodes", []) + node.get("floating_nodes", []):
            found = walk(child, ws_name)
            if found is not None:
                return found
        return None

    return walk(tree)



def _focus_notification_window(app_name, desktop_entry="", summary="", nid=None, is_history=False):
    """Focus the Sway window corresponding to a notification (or invoke mako action)."""
    app_l = (app_name or "").strip().lower()
    desk_l = (desktop_entry or "").strip().lower()
    sum_l = (summary or "").strip().lower()

    if not is_history and nid is not None:
        _mako(["invoke", "-n", str(nid), "default"])

    if app_l == "ai usage":
        subprocess.Popen([os.path.expanduser("~/.local/bin/ai-usage-popup")],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True

    try:
        tree = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True, timeout=2).stdout)
    except Exception:
        return False

    windows = []
    def walk(node, ws=None):
        if node.get("type") == "workspace":
            ws = node.get("name")
        if node.get("type") in ("con", "floating_con") and node.get("id") and (node.get("nodes") == [] and node.get("floating_nodes") == []):
            props = node.get("window_properties") or {}
            windows.append({
                "id": node["id"],
                "ws": ws,
                "app": (node.get("app_id") or props.get("class") or props.get("instance") or "").lower(),
                "title": (node.get("name") or "").lower(),
            })
        for child in node.get("nodes", []) + node.get("floating_nodes", []):
            walk(child, ws)
    walk(tree)

    tokens = [t for t in (desk_l, app_l) if t and t not in ("notification", "notify-send", "system")]
    if app_l:
        tokens.extend([w for w in app_l.replace("-", " ").split() if len(w) >= 3])

    best = None
    best_score = 0
    for w in windows:
        score = 0
        for tok in tokens:
            if w["app"] == tok:
                score += 10
            elif tok in w["app"] or (w["app"] and w["app"] in tok):
                score += 6
            if tok in w["title"]:
                score += 3
        if sum_l and len(sum_l) >= 4 and sum_l in w["title"]:
            score += 5
        if score > best_score:
            best_score = score
            best = w

    if best is not None:
        cmd = f"workspace \"{best['ws']}\"; [con_id={best['id']}] focus" if best.get("ws") else f"[con_id={best['id']}] focus"
        subprocess.run(["swaymsg", cmd], capture_output=True, text=True, timeout=1.5)
        return True
    return False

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
    from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango
    import animations
    from media_island import DynamicIslandPlayer

    def _label(text, *classes, xalign=0.0, wrap=False):
        lbl = Gtk.Label(label=text)
        lbl.set_xalign(xalign)
        if wrap:
            lbl.set_line_wrap(True)
            lbl.set_max_width_chars(40)
        else:
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.set_max_width_chars(38)
        for c in classes:
            lbl.get_style_context().add_class(c)
        return lbl

    def _icon_btn(glyph, tip, cb, *classes):
        b = Gtk.Button(label=glyph)
        b.set_tooltip_text(tip)
        for c in classes:
            b.get_style_context().add_class(c)
        b.connect("clicked", lambda *_: cb())
        return b

    class CenterPopup(Gtk.Window):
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
            self._root.get_style_context().add_class("notif-panel")
            self._root.set_halign(Gtk.Align.CENTER)
            self._root.set_valign(Gtk.Align.START)
            self._root.set_margin_end(56)
            self.add(self._root)

            # ---- Current Window Info -----------------------------------------
            self._win_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self._win_box.get_style_context().add_class("win-section")
            self._root.pack_start(self._win_box, False, False, 0)

            sep = Gtk.Separator()
            sep.get_style_context().add_class("notif-sep")
            self._root.pack_start(sep, False, False, 0)

            # ---- Dynamic Island Media Controls -------------------------------
            self._media_island = DynamicIslandPlayer(compact=True, on_focus=self.close_popup)
            self._media_island.set_margin_start(12)
            self._media_island.set_margin_end(12)
            self._media_island.set_margin_top(6)
            self._media_island.set_margin_bottom(6)
            self._root.pack_start(self._media_island, False, False, 0)

            sep2 = Gtk.Separator()
            sep2.get_style_context().add_class("notif-sep")
            self._root.pack_start(sep2, False, False, 0)

            # ---- Notification Center -----------------------------------------
            head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            head.get_style_context().add_class("wifi-header")
            head.pack_start(_label("󰂚  Notifications", "title"), True, True, 0)
            self._dnd_btn = _icon_btn("󰂛", "Toggle Do Not Disturb", self._toggle_dnd, "notif-icon-btn")
            self._clear_btn = _icon_btn("󰎟", "Clear active notifications", self._clear_all, "notif-icon-btn")
            close_btn = _icon_btn("󰅖", "Close (Esc)", self.close_popup, "notif-icon-btn")
            for w in (self._dnd_btn, self._clear_btn, close_btn):
                head.pack_start(w, False, False, 0)
            self._root.pack_start(head, False, False, 0)

            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_max_content_height(360)
            scroll.set_propagate_natural_height(True)
            self._list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            self._list.get_style_context().add_class("notif-list")
            scroll.add(self._list)
            self._root.pack_start(scroll, True, True, 0)

            self._last_win = None
            self._media_anim_id = GLib.timeout_add(120, self._media_island.tick)
            self._media_poll_id = GLib.timeout_add_seconds(1, lambda: (self._media_island.refresh(), True)[1])
            self._reload()

        def _load_css(self, *_):
            provider = Gtk.CssProvider()
            try:
                provider.load_from_path(CSS_PATH)
                Gtk.StyleContext.add_provider_for_screen(
                    Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
            except GLib.Error:
                pass

        def _reload_window(self):
            for c in self._win_box.get_children():
                self._win_box.remove(c)
            win = _focused_window()
            if win is not None:
                self._last_win = win
            else:
                win = self._last_win
            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            top.pack_start(_label("ACTIVE WINDOW", "win-kicker"), True, True, 0)
            if win and win.get("workspace"):
                top.pack_start(_label(f"ws {win['workspace']}", "notif-badge"), False, False, 0)
            if win and win.get("floating"):
                top.pack_start(_label("floating", "notif-badge"), False, False, 0)
            self._win_box.pack_start(top, False, False, 0)

            if not win:
                self._win_box.pack_start(_label("Desktop (no focused window)", "win-title"), False, False, 0)
            else:
                self._win_box.pack_start(_label(win["app"], "win-app"), False, False, 0)
                if win["title"]:
                    self._win_box.pack_start(_label(win["title"], "win-title", wrap=True), False, False, 0)
                bits = []
                if win.get("width") and win.get("height"):
                    bits.append(f"{win['width']}×{win['height']}")
                if win.get("pid"):
                    bits.append(f"PID {win['pid']}")
                if win.get("xwayland"):
                    bits.append("XWayland")
                if bits:
                    self._win_box.pack_start(_label(" · ".join(bits), "win-meta"), False, False, 0)
            self._win_box.show_all()

        def _reload(self):
            self._reload_window()
            for c in self._list.get_children():
                self._list.remove(c)
            dnd = _is_dnd()
            ctx = self._dnd_btn.get_style_context()
            (ctx.add_class if dnd else ctx.remove_class)("active")
            self._dnd_btn.set_label("󰂛 DND" if dnd else "󰂚")
            self._dnd_btn.set_tooltip_text(
                "Do Not Disturb: ON (click to turn off)" if dnd else "Do Not Disturb: OFF (click to turn on)"
            )

            active = _mako_json("list")
            history = _mako_json("history")
            cleared_ids, before_id = _load_cleared()

            def _keep(item):
                nid = _field(item, "id", default=None)
                if nid is None:
                    return True
                try:
                    n = int(nid)
                    return n > before_id and n not in cleared_ids
                except (TypeError, ValueError):
                    return True

            active = [i for i in active if _keep(i)]
            history = [i for i in history if _keep(i)]

            if not active and not history:
                self._list.pack_start(_label("No notifications", "notif-empty", xalign=0.5), False, False, 0)
            else:
                for item in active:
                    self._list.pack_start(self._make_card(item, is_history=False), False, False, 0)
                for item in history[:15]:
                    self._list.pack_start(self._make_card(item, is_history=True), False, False, 0)
            self._list.show_all()

        def _make_card(self, item, is_history=False):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            ctx = card.get_style_context()
            ctx.add_class("notif-card")
            if is_history:
                ctx.add_class("history")
            urgency = _field(item, "urgency", default="normal")
            if urgency in (2, "critical"):
                ctx.add_class("critical")

            app = str(_field(item, "app_name", "app-name", default="Notification") or "Notification")
            desk = str(_field(item, "desktop_entry", "desktop-entry", default="") or "")
            nid = _field(item, "id", default=None)
            summary = str(_field(item, "summary", default="") or "")
            body = str(_field(item, "body", default="") or "")

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            open_head = Gtk.Button()
            open_head.get_style_context().add_class("notif-open-btn")
            open_head.set_tooltip_text(f"Go to {app} window")
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            hbox.pack_start(_label(app, "notif-app"), True, True, 0)
            if is_history:
                hbox.pack_start(_label("history", "notif-badge"), False, False, 0)
            open_head.add(hbox)
            open_head.connect("clicked", lambda *_a, a=app, d=desk, s=summary, i=nid, h=is_history: self._open_notif(a, d, s, i, h))
            top.pack_start(open_head, True, True, 0)

            if nid is not None:
                btn = _icon_btn(
                    "󰅖",
                    "Clear notification",
                    lambda i=nid, h=is_history: self._dismiss_one(i, h),
                    "notif-dismiss",
                )
                top.pack_start(btn, False, False, 0)
            card.pack_start(top, False, False, 0)

            if summary or body:
                open_body = Gtk.Button()
                open_body.get_style_context().add_class("notif-open-btn")
                open_body.set_tooltip_text(f"Go to {app} window")
                bbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                if summary:
                    bbox.pack_start(_label(summary, "notif-summary", wrap=True), False, False, 0)
                if body:
                    bbox.pack_start(_label(body.strip(), "notif-body", wrap=True), False, False, 0)
                open_body.add(bbox)
                open_body.connect("clicked", lambda *_a, a=app, d=desk, s=summary, i=nid, h=is_history: self._open_notif(a, d, s, i, h))
                card.pack_start(open_body, False, False, 0)
            return card

        def _open_notif(self, app_name, desktop_entry, summary, nid, is_history):
            self.hide()
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            _focus_notification_window(app_name, desktop_entry, summary, nid, is_history)
            self.close_popup()

        def _dismiss_one(self, nid, is_history=False):
            if not is_history:
                _mako(["dismiss", "-n", str(nid)])
            cleared_ids, before_id = _load_cleared()
            try:
                cleared_ids.add(int(nid))
            except (TypeError, ValueError):
                pass
            _save_cleared(cleared_ids, before_id)
            self._reload()

        def _clear_all(self):
            _mako(["dismiss", "--all"])
            all_ids = [
                int(_field(i, "id", default=0))
                for i in (_mako_json("list") + _mako_json("history"))
                if _field(i, "id", default=None) is not None
            ]
            cleared_ids, before_id = _load_cleared()
            _save_cleared(set(), max([before_id] + all_ids))
            self._reload()

        def _toggle_dnd(self):
            _mako(["mode", "-t", "do-not-disturb"])
            self._reload()

        def show_animated(self):
            GtkLayerShell.set_exclusive_zone(self, -1)
            animations._ensure_transparent(self, self._root)
            self.show_all()
            animations.fade_slide_in(self, self._root, BAR_HEIGHT, slide_px=10, duration_ms=140)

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
            if event.keyval == Gdk.KEY_Escape:
                self.close_popup()
                return True
            return False

        def close_popup(self):
            for sid in (getattr(self, "_media_anim_id", None), getattr(self, "_media_poll_id", None)):
                if sid:
                    GLib.source_remove(sid)
            self.destroy()
            self.on_closed()
            return False

    def run_popup():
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

        popup = CenterPopup(quit_app)
        GLib.unix_signal_add(
            GLib.PRIORITY_HIGH, signal.SIGUSR1, lambda: (popup.close_popup(), GLib.SOURCE_REMOVE)[1]
        )
        popup.show_animated()
        Gtk.main()

    import warnings
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    warm.serve_or_run(run_popup)


if __name__ == "__main__":
    if "--toggle-dnd" in sys.argv:
        _mako(["mode", "-t", "do-not-disturb"])
    elif "--clear" in sys.argv:
        _mako(["dismiss", "--all"])
    else:
        main()
