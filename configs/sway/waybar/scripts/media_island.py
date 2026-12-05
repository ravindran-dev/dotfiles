"""Shared Dynamic Island media player widget & MPRIS helpers for GRAPHITE popups."""
import math
import os
import signal
import subprocess
import threading
import time
import urllib.parse

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango

FOCUS_SCRIPT = os.path.expanduser("~/.config/sway/waybar/scripts/media-focus-window.sh")


def fmt_time(sec):
    if sec is None or sec < 0:
        return "0:00"
    s = int(sec)
    m, r = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{r:02d}" if h else f"{m}:{r:02d}"


def _pick_player():
    """Return the active MPRIS player instance name (preferring Playing)."""
    try:
        res = subprocess.run(["playerctl", "-l"], capture_output=True, text=True, timeout=0.8)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        players = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        if not players:
            return None
        for p in players:
            st = subprocess.run(
                ["playerctl", "-p", p, "status"],
                capture_output=True, text=True, timeout=0.5,
            )
            if st.returncode == 0 and st.stdout.strip() == "Playing":
                return p
        return players[0]
    except Exception:
        return None


def query_player():
    """Return current MPRIS player state dict, or None if no player is active."""
    inst = _pick_player()
    if not inst:
        return None
    fmt = "{{status}}\t{{title}}\t{{artist}}\t{{playerName}}\t{{mpris:artUrl}}\t{{position}}\t{{mpris:length}}"
    try:
        res = subprocess.run(
            ["playerctl", "-p", inst, "metadata", "--format", fmt],
            capture_output=True, text=True, timeout=1.0,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return None
        parts = res.stdout.rstrip("\n").split("\t")
        while len(parts) < 7:
            parts.append("")
        status, title, artist, player, art_url, pos_us, len_us = parts[:7]
        pos_s = float(pos_us) / 1_000_000.0 if pos_us.isdigit() else None
        len_s = float(len_us) / 1_000_000.0 if len_us.isdigit() else None
        return {
            "instance": inst,
            "status": status or "Stopped",
            "title": title or "Unknown Track",
            "artist": artist or player or "Media Player",
            "player": player or inst.split(".")[0],
            "art_url": art_url,
            "pos": pos_s,
            "length": len_s,
        }
    except Exception:
        return None


def _run_playerctl(player, *args):
    try:
        cmd = ["playerctl"] + (["-p", player] if player else []) + list(args)
        subprocess.Popen(
            cmd,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def focus_player_window():
    try:
        subprocess.Popen(
            ["sh", FOCUS_SCRIPT],
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


class _WaveArt(Gtk.DrawingArea):
    """Dynamic Island album art or animated waveform badge (44x44)."""

    def __init__(self):
        super().__init__()
        self.set_size_request(44, 44)
        self.pixbuf = None
        self.playing = False
        self.phase = 0.0
        self.connect("draw", self._draw)

    def set_state(self, art_url, playing):
        self.playing = playing
        pb = None
        if art_url and art_url.startswith("file://"):
            path = urllib.parse.unquote(art_url[7:])
            if os.path.isfile(path):
                try:
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 44, 44, True)
                except Exception:
                    pb = None
        self.pixbuf = pb
        self.queue_draw()

    def step(self):
        if self.playing and self.pixbuf is None:
            self.phase += 0.35
            self.queue_draw()

    def _draw(self, _w, cr):
        w, h = 44, 44
        r = 10
        cr.new_sub_path()
        cr.arc(w - r, r, r, -math.pi / 2, 0)
        cr.arc(w - r, h - r, r, 0, math.pi / 2)
        cr.arc(r, h - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.clip()

        if self.pixbuf is not None:
            Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
            cr.paint()
            return False

        cr.set_source_rgba(0.11, 0.11, 0.13, 1.0)
        cr.paint()
        bars = 5
        bw = 3.5
        gap = 3.5
        total_w = bars * bw + (bars - 1) * gap
        x0 = (w - total_w) / 2.0
        for i in range(bars):
            amp = (0.35 + 0.55 * abs(math.sin(self.phase + i * 0.85))) if self.playing else 0.22
            bh = max(6.0, 24.0 * amp)
            bx = x0 + i * (bw + gap)
            by = (h - bh) / 2.0
            cr.set_source_rgba(0.88, 0.88, 0.92, 0.95 if self.playing else 0.45)
            cr.rectangle(bx, by, bw, bh)
            cr.fill()
        return False


class DynamicIslandPlayer(Gtk.Box):
    """Dynamic Island-style media player card for notifications & media popups."""

    def __init__(self, compact=True, on_focus=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.on_focus = on_focus
        self._state = None
        self._seeking = False
        self._last_seek_t = 0.0
        self.get_style_context().add_class("media-island")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._art = _WaveArt()
        self._art.set_valign(Gtk.Align.CENTER)
        top.pack_start(self._art, False, False, 0)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.set_valign(Gtk.Align.CENTER)

        kicker = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        self._dot = Gtk.Label(label="●")
        self._dot.get_style_context().add_class("media-dot")
        self._player_lbl = Gtk.Label(label="NO MEDIA")
        self._player_lbl.set_xalign(0.0)
        self._player_lbl.get_style_context().add_class("media-kicker")
        kicker.pack_start(self._dot, False, False, 0)
        kicker.pack_start(self._player_lbl, True, True, 0)

        self._title_lbl = Gtk.Label(label="Nothing playing")
        self._title_lbl.set_xalign(0.0)
        self._title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._title_lbl.set_max_width_chars(20 if compact else 26)
        self._title_lbl.get_style_context().add_class("media-title")

        self._artist_lbl = Gtk.Label(label="Play music or video to control it here")
        self._artist_lbl.set_xalign(0.0)
        self._artist_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._artist_lbl.set_max_width_chars(22 if compact else 28)
        self._artist_lbl.get_style_context().add_class("media-artist")

        info.pack_start(kicker, False, False, 0)
        info.pack_start(self._title_lbl, False, False, 0)
        info.pack_start(self._artist_lbl, False, False, 0)
        top.pack_start(info, True, True, 0)

        ctrls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        ctrls.set_valign(Gtk.Align.CENTER)
        self._prev_btn = self._btn("󰒮", "Previous song", lambda: self._nav("previous"), "media-ctrl-btn")
        self._play_btn = self._btn("󰐊", "Play / Pause", lambda: self._act("play-pause"), "media-ctrl-btn", "media-play-btn")
        self._next_btn = self._btn("󰒭", "Next song", lambda: self._nav("next"), "media-ctrl-btn")
        self._focus_btn = self._btn("󰖯", "Focus player window", self._focus, "media-ctrl-btn")
        for b in (self._prev_btn, self._play_btn, self._next_btn, self._focus_btn):
            ctrls.pack_start(b, False, False, 0)
        top.pack_end(ctrls, False, False, 0)
        self.pack_start(top, False, False, 0)

        # Native Gtk.Scale timeline slider + timestamps
        self._prog_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._pos_lbl = Gtk.Label(label="0:00")
        self._pos_lbl.get_style_context().add_class("media-time")

        self._scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 100.0, 1.0)
        self._scale.set_draw_value(False)
        self._scale.set_hexpand(True)
        self._scale.set_valign(Gtk.Align.CENTER)
        self._scale.get_style_context().add_class("media-scale")
        self._scale.connect("button-press-event", self._on_scale_press)
        self._scale.connect("button-release-event", self._on_scale_release)
        self._scale.connect("change-value", self._on_scale_change)

        self._len_lbl = Gtk.Label(label="0:00")
        self._len_lbl.get_style_context().add_class("media-time")
        self._prog_box.pack_start(self._pos_lbl, False, False, 0)
        self._prog_box.pack_start(self._scale, True, True, 0)
        self._prog_box.pack_start(self._len_lbl, False, False, 0)
        self.pack_start(self._prog_box, False, False, 0)

        self._last_art = None
        self._querying = False
        self._gone = False
        self.connect("destroy", lambda *_: setattr(self, "_gone", True))
        self._show(query_player())

    @staticmethod
    def _btn(glyph, tip, cb, *classes):
        b = Gtk.Button(label=glyph)
        b.set_tooltip_text(tip)
        for c in classes:
            b.get_style_context().add_class(c)
        b.connect("clicked", lambda *_: cb())
        return b

    def _inst(self):
        return self._state["instance"] if self._state else None

    def _act(self, cmd):
        _run_playerctl(self._inst(), cmd)
        GLib.timeout_add(160, lambda: (self.refresh(), False)[1])

    def _nav(self, direction):
        # If Hertix TUI is running (single-file mpv), signal it directly for queue next/prev
        pid_file = os.path.join(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"), "hertix-tui.pid")
        try:
            with open(pid_file) as f:
                pid = int(f.read().strip())
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if b"hertix" not in f.read().lower():
                    raise ValueError("stale pid file")
            os.kill(pid, signal.SIGUSR1 if direction == "next" else signal.SIGUSR2)
            GLib.timeout_add(250, lambda: (self.refresh(), False)[1])
            return
        except (OSError, ValueError):
            pass
        self._act(direction)

    def _on_scale_press(self, _w, _ev):
        self._seeking = True
        return False

    def _on_scale_release(self, _w, _ev):
        self._seeking = False
        self._commit_seek(self._scale.get_value())
        return False

    def _on_scale_change(self, _w, _scroll, value):
        if not self._state or not self._state.get("length"):
            return False
        length = self._state["length"]
        clamped = max(0.0, min(length, float(value)))
        self._pos_lbl.set_text(fmt_time(clamped))
        now = time.monotonic()
        if not self._seeking or (now - self._last_seek_t >= 0.12):
            self._commit_seek(clamped)
        return False

    def _commit_seek(self, seconds):
        if not self._state or not self._state.get("length"):
            return
        target = max(0.0, min(self._state["length"], float(seconds)))
        self._last_seek_t = time.monotonic()
        _run_playerctl(self._inst(), "position", f"{target:.2f}")

    def seek_delta(self, delta_s):
        arg = f"{abs(delta_s)}+" if delta_s >= 0 else f"{abs(delta_s)}-"
        _run_playerctl(self._inst(), "position", arg)
        GLib.timeout_add(120, lambda: (self.refresh(), False)[1])

    def _focus(self):
        focus_player_window()
        if self.on_focus:
            self.on_focus()

    def tick(self):
        self._art.step()
        return True

    def refresh(self):
        """Query off the UI thread: a hung player must not freeze the popup."""
        if self._querying or self._gone:
            return True
        self._querying = True

        def work():
            st = query_player()
            GLib.idle_add(done, st)

        def done(st):
            self._querying = False
            if not self._gone:
                self._show(st)
            return False

        threading.Thread(target=work, daemon=True).start()
        return True

    def _show(self, st):
        self._state = st
        dctx = self._dot.get_style_context()
        if not st:
            dctx.remove_class("is-playing")
            dctx.remove_class("is-paused")
            self._player_lbl.set_text("DYNAMIC ISLAND · IDLE")
            self._title_lbl.set_text("Nothing playing")
            self._artist_lbl.set_text("Start playback to control here")
            self._play_btn.set_label("󰐊")
            self._art.set_state(None, False)
            self._last_art = None
            self._prog_box.set_visible(False)
            for b in (self._prev_btn, self._play_btn, self._next_btn, self._focus_btn):
                b.set_sensitive(False)
            return False

        playing = st["status"] == "Playing"
        if playing:
            dctx.add_class("is-playing")
            dctx.remove_class("is-paused")
        else:
            dctx.remove_class("is-playing")
            dctx.add_class("is-paused")
        state_word = "PLAYING" if playing else st["status"].upper()
        self._player_lbl.set_text(f"{st['player'].upper()} · {state_word}")
        self._title_lbl.set_text(st["title"])
        self._artist_lbl.set_text(st["artist"])
        self._play_btn.set_label("󰏤" if playing else "󰐊")

        if st["art_url"] != self._last_art or playing != self._art.playing:
            self._art.set_state(st["art_url"], playing)
            self._last_art = st["art_url"]

        for b in (self._prev_btn, self._play_btn, self._next_btn, self._focus_btn):
            b.set_sensitive(True)

        if st["length"] and st["length"] > 0 and st["pos"] is not None:
            self._prog_box.set_visible(True)
            if not self._seeking:
                self._scale.set_range(0.0, st["length"])
                self._scale.set_value(st["pos"])
                self._pos_lbl.set_text(fmt_time(st["pos"]))
            self._len_lbl.set_text(fmt_time(st["length"]))
        else:
            self._prog_box.set_visible(False)
        return True
