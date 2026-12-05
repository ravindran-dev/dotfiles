#!/usr/bin/env python3
"""GRAPHITE Wi-Fi hotspot popup - opened by the waybar hotspot module.

Replaces the rofi menu with a real panel in the Wi-Fi popup's visual system:
switch to start/stop, inline (revealer) editors for name and password,
show/copy password, live device list with per-device details/disconnect.

Backend is ~/dotfiles/hotspot/hotspot.py (installed next to waybar as
scripts/hotspot.py) imported as a module - one source of truth for the
NetworkManager profile, device names and history.

Keys: Tab/Shift+Tab move between controls, Enter activates/saves,
Esc closes an open editor first, then the popup.  --fixed: open at the
bar position instead of under the pointer (keyboard shortcut).
"""
import datetime as dt
import fcntl
import json
import importlib.util
import ipaddress
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import warm  # noqa: E402  (warm-start, see warm.py)

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gtk, Gdk, GLib, GtkLayerShell

import animations
import hotspot_ctl as ctl

RUN = "/run/user/{}".format(os.getuid())
LOCK_PATH = f"{RUN}/hotspot-popup.lock"
PID_PATH = f"{RUN}/hotspot-popup.pid"
OTHER_PIDS = [f"{RUN}/{n}-popup.pid" for n in ("wifi", "bluetooth", "volume", "calendar", "openwhispr")]
CSS_PATH = os.path.join(HERE, "styles.css")
BACKEND = os.path.join(os.path.dirname(HERE), "scripts", "hotspot.py")

BAR_HEIGHT = 34 + 8 + 6
GAP = 327            # keyboard/fallback right margin: centres the panel under the module
WIDTH = 340          # fixed: content truncates/wraps, the panel never resizes
REFRESH_S = 3

ICON_ON = "\U000F0002"       # 󰀂
ICON_EYE = "\U000F0208"      # 󰈈
ICON_EYE_OFF = "\U000F0209"  # 󰈉
ICON_COPY = "\U000F018F"     # 󰆏
ICON_EDIT = "\U000F03EB"     # 󰏫
ICON_PHONE = "\U000F011C"    # 󰄜
ICON_WARN = "\U000F0026"     # 󰀦
ICON_LINK = "\U000F05A9"     # 󰖩
ICON_CHEVRON = "›"


def _load_backend():
    spec = importlib.util.spec_from_file_location("hotspot_backend", BACKEND)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hs = _load_backend()


# ---------------------------------------------------------------- helpers
def _label(text, *classes, xalign=0.0, hexpand=False, ellipsize=False):
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(xalign)
    lbl.set_hexpand(hexpand)
    if ellipsize:
        from gi.repository import Pango
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_max_width_chars(ellipsize if isinstance(ellipsize, int) and ellipsize is not True else 18)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


def _icon_button(glyph, tooltip, cb):
    b = Gtk.Button(label=glyph)
    b.set_tooltip_text(tooltip)
    b.set_valign(Gtk.Align.CENTER)
    for c in ("wifi-flat", "hs-icon-btn"):
        b.get_style_context().add_class(c)
    b.connect("clicked", lambda *_: cb())
    return b


def _text_button(text, cb, primary=False):
    b = Gtk.Button(label=text)
    b.get_style_context().add_class("hs-btn")
    if primary:
        b.get_style_context().add_class("hs-btn-primary")
    b.connect("clicked", lambda *_: cb())
    return b


def _sep():
    s = Gtk.Box()
    s.get_style_context().add_class("wifi-separator")
    return s


def _run_bg(fn, done):
    """Run fn() off the GTK thread; done(result, error) back on it."""
    def worker():
        try:
            res, err = fn(), None
        except BaseException as e:  # backend raises RuntimeError / SystemExit
            res, err = None, str(e) or e.__class__.__name__
        GLib.idle_add(done, res, err)
    threading.Thread(target=worker, daemon=True).start()


def _fmt_duration(seconds):
    try:
        s = int(seconds)
    except (TypeError, ValueError):
        return ""
    h, m = divmod(s // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def read_state():
    """Snapshot of everything the panel shows (runs in a worker thread)."""
    st = {"exists": hs.exists(), "active": False, "ssid": "", "band": "", "channel": "",
          "clients": [], "recent": [], "paused": ctl.paused(), "plan": ctl.plan(),
          "concurrent": ctl.iface_exists(ctl.VIF)}
    if not st["exists"]:
        return st
    st["active"] = ctl.is_active(hs)
    vals = hs.nm("-g", "802-11-wireless.ssid,802-11-wireless.band,802-11-wireless.channel,connection.uuid",
                 "connection", "show", hs.PROFILE).splitlines()
    st["ssid"], st["band"], st["channel"], st["uuid"] = (vals + ["", "", "", ""])[:4]
    if st["active"]:
        st["clients"] = read_clients()
    st["recent"] = read_recent({c["mac"] for c in st["clients"]})
    return st


def read_recent(connected, days=7):
    """Known devices seen recently but not associated right now."""
    out = []
    try:
        with hs.db() as con:
            rows = con.execute("SELECT mac, COALESCE(alias, hostname, ''), last_seen FROM devices "
                               "ORDER BY last_seen DESC LIMIT 12").fetchall()
    except Exception:
        return out
    cutoff = time.time() - days * 86400
    for mac, name, last_seen in rows:
        if mac in connected:
            continue
        try:
            ts = dt.datetime.fromisoformat(last_seen).timestamp()
        except (TypeError, ValueError):
            continue
        if ts >= cutoff:
            out.append({"mac": mac, "name": name or "Wi-Fi device", "last_seen": ts})
    return out


def _ago(ts):
    s = int(time.time() - ts)
    if s < 90:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


def _iface_ipv4(iface: str) -> str:
    out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", iface], text=True, capture_output=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if "inet" in parts:
            return parts[parts.index("inet") + 1].split("/", 1)[0]
    return "10.42.0.1"


def _dns_read_name(buf: bytes, off: int) -> tuple[str, int]:
    labels = []
    jumped = False
    orig_off = off
    seen = set()
    while off < len(buf):
        if off in seen:
            break
        seen.add(off)
        ln = buf[off]
        if ln == 0:
            off += 1
            break
        if (ln & 0xC0) == 0xC0 and off + 1 < len(buf):
            ptr = ((ln & 0x3F) << 8) | buf[off + 1]
            if not jumped:
                orig_off = off + 2
                jumped = True
            off = ptr
        else:
            off += 1
            labels.append(buf[off:off + ln].decode("utf-8", "replace"))
            off += ln
    return ".".join(labels), (orig_off if jumped else off)


def _dnsmasq_ptr(ip: str, server: str) -> str | None:
    """Query NetworkManager's local dnsmasq directly for a DHCP client's hostname."""
    try:
        rev = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
        pkt = bytearray(b"\xab\xcd\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00")
        for part in rev.split("."):
            b = part.encode("ascii")
            pkt.append(len(b))
            pkt.extend(b)
        pkt.extend(b"\x00\x00\x0c\x00\x01")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.25)
            sock.sendto(pkt, (server, 53))
            resp, _ = sock.recvfrom(512)
        if len(resp) < 12 or struct.unpack("!H", resp[6:8])[0] < 1:
            return None
        _, off = _dns_read_name(resp, 12)
        off += 4  # qtype + qclass
        _, off = _dns_read_name(resp, off)
        if off + 10 > len(resp):
            return None
        rtype, _, _, rdlen = struct.unpack("!HHIH", resp[off:off + 10])
        off += 10
        if rtype == 12 and off + rdlen <= len(resp):
            name, _ = _dns_read_name(resp, off)
            host = name.split(".")[0].strip()
            return host or None
    except Exception:
        return None
    return None


def read_clients():
    """Associated stations - no privileged lease-file read (that would raise a
    polkit prompt every few seconds); IPs come from the neighbour table."""
    iface = hs.hotspot_interface()
    clients = {}
    dump = subprocess.run(["iw", "dev", iface, "station", "dump"], text=True, capture_output=True).stdout
    cur = None
    for line in dump.splitlines():
        line = line.strip()
        if line.startswith("Station "):
            mac = line.split()[1].lower()
            cur = clients[mac] = {"mac": mac, "ip": "", "name": "Wi-Fi device"}
        elif cur and line.startswith("signal:"):
            cur["signal"] = line.split(":", 1)[1].split()[0]
        elif cur and line.startswith("connected time:"):
            cur["duration"] = _fmt_duration(line.split(":", 1)[1].split()[0])
        elif cur and line.startswith("rx bytes:"):
            cur["rx"] = int(line.split(":", 1)[1])
        elif cur and line.startswith("tx bytes:"):
            cur["tx"] = int(line.split(":", 1)[1])
    neigh = subprocess.run(["ip", "-4", "neigh", "show", "dev", iface], text=True, capture_output=True).stdout
    for line in neigh.splitlines():
        p = line.split()
        if "lladdr" in p:
            mac = p[p.index("lladdr") + 1].lower()
            if mac in clients:
                try:
                    ipaddress.ip_address(p[0])
                    clients[mac]["ip"] = p[0]
                except ValueError:
                    pass
    try:  # hostapd mode: names from our own dnsmasq leases
        for line in (ctl.RUN_DIR / "leases").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[1].lower() in clients:
                cl = clients[parts[1].lower()]
                cl["ip"] = cl["ip"] or parts[2]
                if parts[3] != "*":
                    cl["name"] = parts[3]
    except OSError:
        pass
    gw = _iface_ipv4(iface) if clients else "10.42.0.1"
    for c in clients.values():
        if c["ip"] and c["name"] == "Wi-Fi device":
            ptr_name = _dnsmasq_ptr(c["ip"], gw)
            if ptr_name:
                c["name"] = ptr_name
            else:
                r = subprocess.run(["getent", "hosts", c["ip"]], text=True, capture_output=True).stdout.split()
                if len(r) > 1:
                    c["name"] = r[1].split(".")[0]
        try:
            fn = hs.friendly_name(c["mac"], c["name"])
            if fn and (fn != "Wi-Fi device" or c["name"] == "Wi-Fi device"):
                c["name"] = fn
        except Exception:
            pass
    try:  # record history so devices that leave show up under "Recent"
        hs.persist_devices([{**c, "tx_bytes": c.get("tx", 0), "rx_bytes": c.get("rx", 0)}
                            for c in clients.values()])
    except Exception:
        pass
    return sorted(clients.values(), key=lambda c: c["name"].lower())


def _human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ---------------------------------------------------------------- popup
class HotspotPopup(Gtk.Window):
    def __init__(self, on_closed, fixed=False):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.on_closed = on_closed
        self.fixed = fixed
        self.state = None
        self.password = None
        self.password_visible = False
        self.busy = False
        self.expanded_mac = None
        self.editors = []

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
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("button-press-event", self._on_outside_click)
        self.connect("key-press-event", self._on_key)
        self.connect("realize", self._load_css)

        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.get_style_context().add_class("wifi-popup-panel")
        self._root.set_halign(Gtk.Align.END)
        self._root.set_valign(Gtk.Align.START)
        self._root.set_size_request(WIDTH, -1)
        self.add(self._root)

        self._build()
        pre = _PREFETCH.get("state")
        if pre is not None and time.time() - _PREFETCH.get("at", 0) < 30:
            # warm start: render instantly from the prefetched state, refresh now
            self.state = pre
            GLib.idle_add(lambda: (self.reload(), False)[1])
        else:
            try:
                self.state = read_state()
            except Exception as e:  # noqa: BLE001 - show it in the panel
                self.state = {"exists": False, "active": False, "clients": []}
                self._show_error(str(e))
        self.render()
        GLib.timeout_add_seconds(REFRESH_S, self._tick)

    # ---- chrome ---------------------------------------------------------
    def _load_css(self, *_):
        provider = Gtk.CssProvider()
        try:
            provider.load_from_path(CSS_PATH)
        except GLib.Error as e:
            print(f"styles.css failed to load: {e}", file=sys.stderr)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def show_animated(self):
        animations.show_at_pointer(self, self._root, BAR_HEIGHT, GAP)

    # ---- layout ---------------------------------------------------------
    def _build(self):
        # header: title + status line | switch
        head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        head.get_style_context().add_class("wifi-header")
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.pack_start(_label("Hotspot", "title"), False, False, 0)
        self._status = _label("", "secondary", ellipsize=30)
        titles.pack_start(self._status, False, False, 0)
        head.pack_start(titles, True, True, 0)
        # switch flush right; the spinner sits LEFT of it and takes no space
        # unless something is actually in progress
        self._switch = Gtk.Switch()
        self._switch.set_valign(Gtk.Align.CENTER)
        self._switch_handler = self._switch.connect("state-set", self._on_switch)
        head.pack_end(self._switch, False, False, 0)
        self._spinner = Gtk.Spinner()
        self._spinner.set_no_show_all(True)
        head.pack_end(self._spinner, False, False, 8)
        self._root.pack_start(head, False, False, 0)

        self._error = _label("", "hs-error")
        self._error.set_line_wrap(True)
        self._error.set_max_width_chars(36)
        self._error.set_no_show_all(True)
        self._root.pack_start(self._error, False, False, 0)

        self._body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self._root.pack_start(self._body, False, False, 0)

        # footer
        self._root.pack_end(self._footer(), False, False, 0)

    def _footer(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(_sep(), False, False, 0)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        row = Gtk.ListBoxRow()
        row.get_style_context().add_class("wifi-row")
        row.get_style_context().add_class("hs-footer-row")
        inner = Gtk.Box(spacing=8)
        inner.pack_start(_label("Hotspot Settings…", "hs-link", hexpand=True), True, True, 0)
        row.add(inner)
        lb.add(row)
        lb.connect("row-activated", lambda *_: self._open_settings())
        box.pack_start(lb, False, False, 0)
        return box

    def _section(self, text):
        return _label(text.upper(), "wifi-section-label")

    def _kv_row(self, key, value_widget, on_activate=None, extra=()):
        """A 40px list row: key ............ value [buttons] ›"""
        row = Gtk.ListBoxRow()
        row.get_style_context().add_class("wifi-row")
        row.set_activatable(on_activate is not None)
        box = Gtk.Box(spacing=6)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.pack_start(_label(key, "hs-key"), False, False, 0)
        box.pack_start(Gtk.Box(), True, True, 0)
        box.pack_start(value_widget, False, False, 0)
        for w in extra:
            box.pack_start(w, False, False, 0)
        if on_activate is not None:
            box.pack_start(_label(ICON_CHEVRON, "hs-chevron"), False, False, 2)
        row.add(box)
        row._activate = on_activate
        return row

    def _editor(self, placeholder, initial, validate, save, password=False):
        """Inline revealer: entry + Cancel/Save. Returns (revealer, open_fn)."""
        rev = Gtk.Revealer()
        rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        rev.set_transition_duration(160)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.get_style_context().add_class("hs-editor")
        entry = Gtk.Entry()
        entry.get_style_context().add_class("wifi-password")
        entry.set_placeholder_text(placeholder)
        if password:
            entry.set_visibility(False)
            entry.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, "view-reveal-symbolic")
            entry.connect("icon-press", lambda e, *_: e.set_visibility(not e.get_visibility()))
        hint = _label("", "secondary", "hs-hint")
        btns = Gtk.Box(spacing=6)
        btns.set_halign(Gtk.Align.END)

        def close():
            rev.set_reveal_child(False)
            GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)

        def submit(*_):
            value = entry.get_text()
            msg = validate(value)
            if msg:
                hint.set_text(msg)
                hint.get_style_context().add_class("hs-invalid")
                return
            close()
            save(value)

        cancel = _text_button("Cancel", close)
        ok = _text_button("Save", submit, primary=True)
        entry.connect("activate", submit)
        btns.pack_start(cancel, False, False, 0)
        btns.pack_start(ok, False, False, 0)
        box.pack_start(entry, False, False, 0)
        box.pack_start(hint, False, False, 0)
        box.pack_start(btns, False, False, 0)
        rev.add(box)

        def open_():
            for other in self.editors:
                if other is not rev:
                    other.set_reveal_child(False)
            entry.set_text(initial() or "")
            hint.set_text(placeholder_hint)
            hint.get_style_context().remove_class("hs-invalid")
            rev.set_reveal_child(not rev.get_reveal_child())
            if rev.get_reveal_child():
                GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)
                entry.grab_focus()

        placeholder_hint = ("8–63 characters · Enter to save · Esc to cancel" if password
                            else "1–32 bytes · Enter to save · Esc to cancel")
        self.editors.append(rev)
        return rev, open_

    # ---- render -----------------------------------------------------------
    def _spin(self, on):
        self._spinner.set_visible(on)
        (self._spinner.start if on else self._spinner.stop)()

    def _set_loading(self):
        self._status.set_text("Reading NetworkManager…")
        self._spin(True)
        self._switch.set_sensitive(False)

    def render(self):
        st = self.state
        for c in self._body.get_children():
            self._body.remove(c)
        self.editors = []

        self._switch.handler_block(self._switch_handler)
        self._switch.set_active(bool(st and st["active"]))
        self._switch.set_state(bool(st and st["active"]))
        self._switch.handler_unblock(self._switch_handler)
        self._switch.set_sensitive(not self.busy)
        if not self.busy:
            self._spin(False)

        if not st["exists"]:
            self._status.set_text("Not set up yet")
            self._body.pack_start(_sep(), False, False, 0)
            msg = _label("Share this laptop's connection over Wi-Fi.\n"
                         "A WPA2 network is created with a random password.",
                         "secondary", "hs-empty")
            msg.set_line_wrap(True)
            self._body.pack_start(msg, False, False, 0)
            b = _text_button("Set up hotspot", self._setup, primary=True)
            b.set_margin_start(16)
            b.set_margin_end(16)
            b.set_margin_bottom(10)
            self._body.pack_start(b, False, False, 0)
            self._body.show_all()
            return

        self._impact_row(st)
        n = len(st["clients"])
        band = {"bg": "2.4 GHz", "a": "5 GHz"}.get(st["band"], st["band"] or "auto")
        if self.busy:
            pass
        elif st["active"]:
            self._status.set_text(f"Sharing · {n} device{'s' if n != 1 else ''} · {band}")
        else:
            self._status.set_text("Off")

        # ---- NETWORK
        self._body.pack_start(_sep(), False, False, 0)
        self._body.pack_start(self._section("Network"), False, False, 0)
        net = Gtk.ListBox()
        net.set_selection_mode(Gtk.SelectionMode.NONE)
        net.connect("row-activated", lambda _l, r: r._activate and r._activate())

        name_rev, open_name = self._editor(
            "Network name", lambda: self.state["ssid"],
            lambda v: None if 1 <= len(v.encode()) <= 32 else "Name must be 1–32 bytes",
            lambda v: self._modify("802-11-wireless.ssid", v, "Name saved"))
        net.add(self._kv_row("Name", _label(st["ssid"], "hs-value", ellipsize=16), open_name))
        net.add(self._wrap_row(name_rev))

        masked = self.password if (self.password_visible and self.password) else "••••••••••"
        self._pw_label = _label(masked, "hs-value", "hs-mono")
        self._pw_label.set_selectable(self.password_visible)
        eye = _icon_button(ICON_EYE_OFF if self.password_visible else ICON_EYE,
                           "Hide password" if self.password_visible else "Show password",
                           self._toggle_password)
        copy = _icon_button(ICON_COPY, "Copy password", self._copy_password)
        pw_rev, open_pw = self._editor(
            "New password", lambda: "",
            lambda v: None if (8 <= len(v) <= 63 and v.isascii()) else "Use 8–63 ASCII characters",
            lambda v: self._modify("wifi-sec.psk", v, "Password saved", password=v), password=True)
        net.add(self._kv_row("Password", self._pw_label, open_pw, extra=(eye, copy)))
        net.add(self._wrap_row(pw_rev))

        net.add(self._kv_row("Security", _label(f"WPA2 · {band}" + (f" · ch {st['channel']}" if st["channel"] not in ("", "0") else ""),
                                                 "hs-value", "secondary")))
        self._body.pack_start(net, False, False, 0)

        # ---- DEVICES
        self._body.pack_start(_sep(), False, False, 0)
        self._body.pack_start(self._section(f"Devices · {n}" if st["active"] else "Devices"), False, False, 0)
        if not st["active"]:
            self._body.pack_start(self._wrapped("Turn on the hotspot to share this connection."), False, False, 0)
        elif not n:
            self._body.pack_start(self._wrapped("No devices connected yet."), False, False, 0)
        else:
            dev = Gtk.ListBox()
            dev.set_selection_mode(Gtk.SelectionMode.NONE)
            dev.connect("row-activated", lambda _l, r: r._activate and r._activate())
            for c in st["clients"]:
                for r in self._device_rows(c):
                    dev.add(r)
            self._body.pack_start(dev, False, False, 0)
        if st.get("recent"):
            self._body.pack_start(self._section("Recent"), False, False, 0)
            rec = Gtk.ListBox()
            rec.set_selection_mode(Gtk.SelectionMode.NONE)
            rec.connect("row-activated", lambda _l, r: r._activate and r._activate())
            for c in st["recent"][:5]:
                for r in self._device_rows(c, recent=True):
                    rec.add(r)
            self._body.pack_start(rec, False, False, 0)
        self._body.show_all()

    def _impact_row(self, st):
        """One quiet line saying what the hotspot does to this laptop's Wi-Fi."""
        p = st.get("plan") or {}
        link = p.get("link")
        if st["active"]:
            text = (f"{ICON_LINK}  Keeps Wi-Fi: {link['ssid']}" if st.get("concurrent") and link
                    else f"{ICON_WARN}  Using the Wi-Fi card - laptop offline while sharing")
            warn = not st.get("concurrent")
        elif p.get("uplink"):
            text, warn = f"{ICON_LINK}  Online via {p['uplink']} · Wi-Fi card will share", False
        elif link and p.get("disconnects"):
            text, warn = f"{ICON_WARN}  Starting will disconnect {link['ssid']}", True
        elif link:
            text, warn = f"{ICON_LINK}  Stays online via {link['ssid']} (ch {link['channel']})", False
        else:
            return
        lbl = _label(text, "hs-impact", ellipsize=40)
        self._impact_lbl = lbl
        if warn:
            lbl.get_style_context().add_class("hs-impact-warn")
        lbl.set_tooltip_text(p.get("reason") or None)
        self._body.pack_start(lbl, False, False, 0)

    def _confirm_row(self, reason, alt=None):
        """Inline 'this will cut your internet' confirmation (no modal dialogs).
        alt: a saved network on a shareable channel (plan()["alt"]) - offered
        as the primary choice: share from it and stay online."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.get_style_context().add_class("hs-editor")
        box.get_style_context().add_class("hs-confirm")
        msg = _label(f"{ICON_WARN}  Your Wi-Fi will disconnect", "hs-key")
        if alt:
            reason += (f" Share from {alt['ssid']} instead to stay online - "
                       f"you're switched back when the hotspot stops.")
        elif reason and "channel" in reason:
            reason += (" Tip: connect once to your router's 2.4 GHz network "
                       "to get a stay-online option here.")
        why = _label(reason,
                     "secondary", "hs-small")
        why.set_line_wrap(True)
        why.set_max_width_chars(36)
        btns = Gtk.Box(spacing=6)
        btns.set_halign(Gtk.Align.END)

        self._confirm_open = True

        def cancel():
            self._confirm_open = False
            box.destroy()
            self.render()

        def go():
            self._confirm_open = False
            box.destroy()
            self._start(allow_disconnect=True)

        def go_alt():
            self._confirm_open = False
            box.destroy()
            self._start(via_alt=True)
        btns.pack_start(_text_button("Cancel", cancel), False, False, 0)
        btns.pack_start(_text_button("Start anyway", go, primary=not alt), False, False, 0)
        rows = [msg, why]
        if alt:
            # full-width primary choice above the others: stay online
            rows.append(_text_button(f"Use {alt['ssid']} & share", go_alt, primary=True))
        rows.append(btns)
        for w in rows:
            box.pack_start(w, False, False, 0)
        self._body.pack_start(box, False, False, 0)
        self._body.reorder_child(box, 0)
        box.show_all()
        # the box says it all - hide the one-line warning under it
        if getattr(self, "_impact_lbl", None) is not None:
            self._impact_lbl.hide()

    def _wrapped(self, text):
        lbl = _label(text, "secondary", "hs-empty")
        lbl.set_line_wrap(True)
        lbl.set_max_width_chars(36)
        return lbl

    def _wrap_row(self, widget):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.set_selectable(False)
        row.get_style_context().add_class("hs-editor-row")
        row.add(widget)
        return row

    def _device_rows(self, c, recent=False):
        expanded = self.expanded_mac == c["mac"]
        is_paused = c["mac"] in (self.state or {}).get("paused", set())
        row = Gtk.ListBoxRow()
        row.get_style_context().add_class("wifi-row")
        box = Gtk.Box(spacing=8)
        box.set_margin_top(4)
        box.set_margin_bottom(4)
        box.pack_start(_label(ICON_PHONE, "hs-device-icon"), False, False, 0)
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        names.pack_start(_label(c["name"], "ssid", ellipsize=True), False, False, 0)
        sub = ("Paused · " if is_paused else "") + (f"Left {_ago(c['last_seen'])}" if recent else (c["ip"] or c["mac"]))
        names.pack_start(_label(sub, "secondary", "hs-small"), False, False, 0)
        box.pack_start(names, True, True, 0)
        if recent:
            row.get_style_context().add_class("hs-recent")
        if c.get("signal") and not recent:
            box.pack_start(_label(f"{c['signal']} dBm", "secondary", "hs-small"), False, False, 0)
        box.pack_start(_label("⌄" if expanded else ICON_CHEVRON, "hs-chevron"), False, False, 2)
        row.add(box)

        def toggle():
            self.expanded_mac = None if expanded else c["mac"]
            self.render()
        row._activate = toggle
        rows = [row]
        if expanded:
            d = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            d.get_style_context().add_class("hs-details")
            info = ((("MAC", c["mac"]), ("Status", "Not connected"), ("Last seen", _ago(c["last_seen"])))
                    if recent else
                    (("MAC", c["mac"]), ("IP", c["ip"] or "—"),
                     ("Connected", c.get("duration") or "—"),
                     ("Traffic", f"↓ {_human_bytes(c.get('tx'))}  ↑ {_human_bytes(c.get('rx'))}")))
            for k, v in info:
                line = Gtk.Box(spacing=8)
                line.pack_start(_label(k, "hs-key", "hs-small"), False, False, 0)
                line.pack_end(_label(v, "hs-value", "hs-mono", "hs-small"), False, False, 0)
                d.pack_start(line, False, False, 0)
            acts = Gtk.Box(spacing=6)
            acts.set_halign(Gtk.Align.END)
            acts.set_margin_top(6)
            rename_rev, open_rename = self._editor(
                "Device name", lambda: c["name"],
                lambda v: None if 1 <= len(v) <= 64 else "1–64 characters",
                lambda v: self._rename_device(c["mac"], v))
            acts.pack_start(_text_button("Rename", open_rename), False, False, 0)
            if is_paused:
                acts.pack_start(_text_button("Resume internet", lambda: self._pause(c, False), primary=True), False, False, 0)
            elif not recent:
                acts.pack_start(_text_button("Pause", lambda: self._pause(c, True)), False, False, 0)
            if not recent:
                acts.pack_start(_text_button("Disconnect", lambda: self._disconnect(c)), False, False, 0)
            d.pack_start(acts, False, False, 0)
            if recent:
                note = _label("A hotspot can't pull a device back - rejoin from the device's "
                              "Wi-Fi list. It reconnects automatically if it remembers this network.",
                              "secondary", "hs-small")
                note.set_line_wrap(True)
                note.set_max_width_chars(36)
                d.pack_start(note, False, False, 4)
            d.pack_start(rename_rev, False, False, 0)
            rows.append(self._wrap_row(d))
        return rows

    # ---- data -------------------------------------------------------------
    def reload(self):
        def done(st, err):
            if err:
                self._show_error(err)
                st = self.state or {"exists": False, "active": False, "clients": []}
            self.state = st
            # don't rebuild under an open editor or the "will disconnect"
            # box - render() replaces the body and would wipe them away
            if not any(r.get_reveal_child() for r in self.editors) \
                    and not getattr(self, "_confirm_open", False):
                self.render()
        _run_bg(read_state, done)

    def _tick(self):
        if not self.busy:
            self.reload()
        return True

    def _show_error(self, msg):
        self._error.set_text(msg.strip()[:220])
        self._error.show()
        GLib.timeout_add_seconds(6, lambda: (self._error.hide(), False)[1])

    # ---- actions ----------------------------------------------------------
    def _on_switch(self, switch, want_on):
        if self.busy:
            return True
        self.busy = True
        self._spin(True)
        switch.set_sensitive(False)
        self._status.set_text("Starting…" if want_on else "Stopping…")

        if want_on:
            p = (self.state or {}).get("plan") or ctl.plan()
            if p.get("disconnects"):
                self.busy = False
                self._spin(False)
                switch.set_sensitive(True)
                self._status.set_text("Off")
                # GTK already flipped the knob visually - put it back until confirmed
                GLib.idle_add(self._set_switch_quiet, False)
                self._confirm_row(p.get("reason", ""), p.get("alt"))
                return True
            self._start()
            return True

        def done(resume, err):
            self.busy = False
            if err:
                self._show_error(err)
            self._status.set_text(f"Stopped · reconnecting to {resume}…" if resume else "Stopped")
            self.reload()
        _run_bg(lambda: ctl.stop(hs), done)
        return True  # we set the real state after NetworkManager answers

    def _set_switch_quiet(self, on):
        self._switch.handler_block(self._switch_handler)
        self._switch.set_active(on)
        self._switch.set_state(on)
        self._switch.handler_unblock(self._switch_handler)
        return False

    def _start(self, allow_disconnect=False, via_alt=False):
        self.busy = True
        self._spin(True)
        self._switch.set_sensitive(False)
        self._status.set_text("Switching network…" if via_alt else "Starting…")

        def done(p, err):
            self.busy = False
            if err:
                self._show_error(err)
            elif p and p["mode"] == "concurrent":
                self._status.set_text("Sharing · Wi-Fi stays connected")
            self.reload()
        _run_bg(lambda: ctl.start(hs, allow_disconnect=allow_disconnect, via_alt=via_alt), done)

    def _setup(self):
        self._set_loading()
        _run_bg(hs.ensure, lambda _r, err: (err and self._show_error(err), self.reload()))

    def _modify(self, key, value, ok_msg, password=None):
        def done(_r, err):
            if err:
                self._show_error(err)
                return
            if password is not None:
                self.password = password
            note = ok_msg + (" · restart hotspot to apply" if self.state.get("active") else "")
            self._status.set_text(note)
            self.reload()
        if key == "wifi-sec.psk":
            _run_bg(lambda: ctl.set_psk(hs.PROFILE, value), done)
        else:
            _run_bg(lambda: hs.nm("connection", "modify", hs.PROFILE, key, value), done)

    def _fetch_password(self, then):
        def done(pw, err):
            if err:
                self._show_error(err)
                return
            self.password = pw
            then()
        _run_bg(lambda: hs.nm("--show-secrets", "-g", "802-11-wireless-security.psk",
                              "connection", "show", hs.PROFILE), done)

    def _toggle_password(self):
        if self.password is None:
            return self._fetch_password(self._toggle_password)
        self.password_visible = not self.password_visible
        self.render()

    def _copy_password(self):
        if self.password is None:
            return self._fetch_password(self._copy_password)
        subprocess.run(["wl-copy", "--sensitive"], input=self.password, text=True)  # kept out of cliphist
        self._status.set_text("Password copied to clipboard")

    def _rename_device(self, mac, alias):
        def work():
            with hs.db() as con:
                con.execute("UPDATE devices SET alias=? WHERE mac=?", (alias[:64], mac))
        _run_bg(work, lambda _r, err: (err and self._show_error(err), self.reload()))

    def _disconnect(self, c):
        """Deauth now. The device usually rejoins by itself; Pause is the
        reversible way to cut its internet."""
        def work():
            if ctl.helper_ready():
                ctl.kick(hs, c["mac"])
            else:
                subprocess.run(["pkexec", "iw", "dev", ctl.ap_iface(hs), "station", "del", c["mac"]],
                               check=True, capture_output=True)
        _run_bg(work, lambda _r, err: (err and self._show_error("Disconnect cancelled or failed"),
                                       self.reload()))

    def _pause(self, c, on):
        def done(_r, err):
            if err:
                self._show_error(str(err))
            else:
                self._status.set_text(f"{c['name']}: internet {'paused' if on else 'resumed'}")
            self.reload()
        _run_bg(lambda: (ctl.pause if on else ctl.resume)(c["mac"]), done)

    def _open_settings(self):
        uuid = (self.state or {}).get("uuid")
        cmd = ["nm-connection-editor"] + ([f"--edit={uuid}"] if uuid else [])
        subprocess.Popen(cmd, start_new_session=True)
        self.close_popup()

    # ---- events -------------------------------------------------------------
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
            open_eds = [r for r in self.editors if r.get_reveal_child()]
            if open_eds:
                for r in open_eds:
                    r.set_reveal_child(False)
                GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.ON_DEMAND)
            else:
                self.close_popup()
            return True
        return False

    def close_popup(self):
        self.destroy()
        self.on_closed()


def _pid_of(path):
    try:
        pid = int(open(path).read().strip())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return None


def cli_toggle():
    """Bar right-click: toggle without the panel - unless starting would cut
    this laptop's Wi-Fi, then open the panel so the user sees the warning."""
    if ctl.is_active(hs):
        ctl.stop(hs)
        hs.notify("Hotspot stopped.")
        return 0
    p = ctl.plan()
    if p["disconnects"]:
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])
    ctl.start(hs)
    hs.notify("Hotspot started" + (" - Wi-Fi stays connected." if p["mode"] == "concurrent" else "."))
    return 0


_PREFETCH = {}


def _prewarm():
    """--serve: read the hotspot state while waiting for a click, and keep it
    fresh (every 25 s) so the panel renders instantly from it. Paused in
    power-saver (the panel then reads state when opened)."""
    import threading

    def loop():
        saver = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "graphite-saver")
        while True:
            if os.path.exists(saver):
                time.sleep(30)
                continue
            try:
                _PREFETCH["state"] = read_state()
                _PREFETCH["at"] = time.time()
            except Exception:
                pass
            time.sleep(25)
    threading.Thread(target=loop, daemon=True).start()


def cli_status():
    on = ctl.is_active(hs)
    mode = "concurrent" if ctl.concurrent_active() else "single"
    tip = ("Hotspot on" + (" - Wi-Fi stays connected" if mode == "concurrent" else " - laptop offline")
           if on else "Hotspot off") + "\nLeft click: settings\nRight click: toggle"
    print(json.dumps({"text": "on" if on else "off", "alt": "active" if on else "inactive",
                      "class": "active" if on else "inactive", "tooltip": tip}))
    return 0


def main():
    if "--status" in sys.argv:
        sys.exit(cli_status())
    if "--toggle" in sys.argv:
        try:
            sys.exit(cli_toggle())
        except Exception as e:  # noqa: BLE001
            hs.notify(str(e))
            sys.exit(1)
    existing = _pid_of(PID_PATH)
    if existing:
        os.kill(existing, signal.SIGUSR1)
        return
    for p in OTHER_PIDS:
        other = _pid_of(p)
        if other:
            os.kill(other, signal.SIGUSR1)
    __import__("threading").Thread(target=subprocess.run, args=(["pkill", "-x", "rofi"],),  # async, reaped
                                   kwargs={"capture_output": True}, daemon=True).start()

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

    popup = HotspotPopup(quit_app, fixed="--fixed" in sys.argv)
    if "--confirm-start" in sys.argv:
        # handed over from the Wi-Fi popup: starting would disconnect Wi-Fi
        p = ctl.plan()
        if p["disconnects"]:
            GLib.idle_add(lambda: (popup._confirm_row(p["reason"], p.get("alt")), False)[1])
        else:
            GLib.idle_add(lambda: (popup._start(), False)[1])
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGUSR1,
                         lambda: (popup.close_popup(), GLib.SOURCE_REMOVE)[1])
    popup.show_animated()
    Gtk.main()


if __name__ == "__main__":
    warm.serve_or_run(main, prewarm=_prewarm)
