#!/usr/bin/env python3
"""Compute the exact Waybar button center-X on the active output.

Popups anchor to the Waybar button's actual layout position rather than the
cursor's pointer coordinates (which shift if the mouse moves or clicks an edge).
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import socket
import struct
import subprocess
import sys
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango  # noqa: E402

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
IGNORE_PREFIXES = ("lo", "veth", "docker", "br-", "virbr", "p2p-")

_PANGO_CTX = None
_FONT_DESCS = {}


def _text_width(text, weight=""):
    global _PANGO_CTX
    if _PANGO_CTX is None:
        win = Gtk.OffscreenWindow()
        lbl = Gtk.Label()
        win.add(lbl)
        _PANGO_CTX = lbl.get_pango_context()
    desc = _FONT_DESCS.get(weight)
    if desc is None:
        spec = f"JetBrainsMono Nerd Font {weight} 13px".strip() if weight else "JetBrainsMono Nerd Font 13px"
        desc = Pango.FontDescription.from_string(spec)
        _FONT_DESCS[weight] = desc
    layout = Pango.Layout(_PANGO_CTX)
    layout.set_font_description(desc)
    layout.set_text(text, -1)
    return layout.get_pixel_size()[0]


def _read_str(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _sway_workspaces():
    sock_path = os.environ.get("SWAYSOCK")
    if not sock_path:
        return [{"name": "1"}]
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(sock_path)
        s.sendall(b"i3-ipc" + struct.pack("<II", 0, 1))  # GET_WORKSPACES = 1
        hdr = s.recv(14)
        if len(hdr) < 14:
            s.close()
            return [{"name": "1"}]
        _magic, length, _mtype = struct.unpack("<6sII", hdr)
        chunks = []
        rem = length
        while rem > 0:
            part = s.recv(rem)
            if not part:
                break
            chunks.append(part)
            rem -= len(part)
        s.close()
        data = json.loads(b"".join(chunks).decode("utf-8"))
        return data or [{"name": "1"}]
    except (OSError, ValueError, struct.error):
        return [{"name": "1"}]


def _media_text():
    cached = _read_str(os.path.join(RUN, "graphite-bar-media.txt"))
    if cached:
        return cached
    try:
        status = subprocess.check_output(
            ["playerctl", "status"], stderr=subprocess.DEVNULL, text=True, timeout=0.25
        ).strip()
        if status in ("Playing", "Paused"):
            title = subprocess.check_output(
                ["playerctl", "metadata", "--format", "{{title}} — {{artist}}"],
                stderr=subprocess.DEVNULL, text=True, timeout=0.25,
            ).strip(" —")
            if len(title) > 20:
                title = title[:19] + "…"
            if title:
                return f"▁▁▁▁▁▁▁▁  {title}"
    except (OSError, subprocess.SubprocessError):
        pass
    return "▁▁▁▁▁▁▁▁"


def _left_positions():
    """Return center-X map for left-cluster buttons (10px bar margin)."""
    # window#waybar margin-left: 10 + 1px border
    x = 11.0
    # #workspaces: padding-left 6, each button min-width 22, padding 0 7, margin-right 3
    x += 6.0
    for ws in _sway_workspaces():
        bw = max(22.0, _text_width(str(ws.get("name", "1"))) + 14.0)
        x += bw + 3.0
    x += 4.0  # bar spacing

    # #custom-media: padding 0 11, border 1 -> +24, margin-right 6
    media_w = _text_width(_media_text()) + 24.0
    media_cx = x + media_w / 2.0
    x += media_w + 6.0 + 4.0  # margin-right 6 + bar spacing 4

    # #ai-usage: margin-left 6, padding 0 3, border 1 -> starts inside at +10
    x += 6.0 + 1.0 + 3.0
    # 3 fixed buttons (claude, codex, antigravity): min-width 26 + margin 3 1 (+2) = 28 each
    return {
        "media": media_cx,
        "ai-claude": x + 14.0,
        "ai-codex": x + 28.0 + 14.0,
        "ai-antigravity": x + 56.0 + 14.0,
        "ai-all": x + 42.0,
    }


def _probe_pulseaudio():
    try:
        mute = subprocess.check_output(
            ["pactl", "get-sink-mute", "@DEFAULT_SINK@"],
            stderr=subprocess.DEVNULL, text=True, timeout=0.35,
        )
        if "yes" in mute.lower():
            return "\U000F075F mute"
        vol = subprocess.check_output(
            ["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
            stderr=subprocess.DEVNULL, text=True, timeout=0.35,
        )
        for tok in vol.split():
            if tok.endswith("%") and tok[:-1].isdigit():
                return f"\U000F057E {tok}"
    except (OSError, subprocess.SubprocessError):
        pass
    return "\U000F057E 50%"


def _probe_network():
    iface = None
    try:
        with open("/proc/net/route", "r", encoding="utf-8") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if len(p) >= 8 and p[1] == "00000000" and (int(p[3], 16) & 0x1):
                    iface = p[0]
                    break
    except OSError:
        pass
    if not iface:
        try:
            for name in sorted(os.listdir("/sys/class/net")):
                if not name.startswith(IGNORE_PREFIXES) and _read_str(f"/sys/class/net/{name}/operstate") == "up":
                    iface = name
                    break
        except OSError:
            pass
    if not iface:
        return "\U000F092E offline"
    if os.path.isdir(f"/sys/class/net/{iface}/wireless"):
        try:
            ssid = subprocess.check_output(
                ["iwgetid", iface, "-r"], stderr=subprocess.DEVNULL, text=True, timeout=0.35
            ).strip()
            if ssid:
                return f"\U000F0928 {ssid}"
        except (OSError, subprocess.SubprocessError):
            pass
        return "\U000F0928 wifi"
    return "\U000F0200 wired"


def _probe_hotspot():
    if os.path.exists("/run/graphite-hotspot/active"):
        return "\U000F0002 on"
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-e", "no", "-f", "NAME", "connection", "show", "--active"],
            stderr=subprocess.DEVNULL, text=True, timeout=0.35,
        )
        if "Waybar-Hotspot" in out.splitlines():
            return "\U000F0002 on"
    except (OSError, subprocess.SubprocessError):
        pass
    return "\U000F0002 off"


def _probe_bluetooth():
    try:
        show = subprocess.check_output(
            ["bluetoothctl", "show"], stderr=subprocess.DEVNULL, text=True, timeout=0.35
        )
        if "Powered: yes" not in show:
            return "\U000F00B2 off"
        devs = subprocess.check_output(
            ["bluetoothctl", "devices", "Connected"], stderr=subprocess.DEVNULL, text=True, timeout=0.35
        ).strip().splitlines()
        if devs:
            parts = devs[0].split(" ", 2)
            if len(parts) == 3:
                return f"\U000F00B1 {parts[2]}"
        return "\U000F00AF on"
    except (OSError, subprocess.SubprocessError):
        return "\U000F00AF on"


def _probe_memory():
    try:
        info = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.strip().split()[0])
                if "MemTotal" in info and "MemAvailable" in info:
                    break
        pct = round((1.0 - info["MemAvailable"] / info["MemTotal"]) * 100.0)
        return f"\U000F035B {pct}%"
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return "\U000F035B 40%"


def _probe_gpu():
    cached = _read_str(os.path.join(RUN, "graphite-bar-gpu.txt"))
    if cached:
        return cached
    st = _read_str("/sys/bus/pci/devices/0000:01:00.0/power/runtime_status")
    if st != "active":
        return "\U000F08AE sleep"
    return "\U000F08AE 0% 45°"


def _probe_battery():
    cap = _read_str("/sys/class/power_supply/BAT0/capacity") or "80"
    st = _read_str("/sys/class/power_supply/BAT0/status")
    if st == "Charging":
        return f"\U000F140B \U000F0079 {cap}%"
    if st == "Not charging":
        return f"\U000F06A5 {cap}%"
    return f"\U000F0079 {cap}%"


def _right_positions(screen_w):
    """Return center-X map for right-cluster buttons measured from right edge."""
    with ThreadPoolExecutor(max_workers=4) as ex:
        f_pa = ex.submit(_probe_pulseaudio)
        f_net = ex.submit(_probe_network)
        f_hs = ex.submit(_probe_hotspot)
        f_bt = ex.submit(_probe_bluetooth)
        pa_txt = f_pa.result()
        net_txt = f_net.result()
        hs_txt = f_hs.result()
        bt_txt = f_bt.result()

    clock_txt = time.strftime("\U000F0954 %a %d %b  %H:%M")

    # Right edge inside margin-right 10 and 1px window border
    rx = float(screen_w) - 11.0

    # custom/power: margin-right 6, border 2, padding 0 11
    power_w = _text_width("\U000F0425") + 24.0
    power_cx = rx - 6.0 - power_w / 2.0
    rx -= (6.0 + power_w + 4.0)

    # clock: margin-right 4, border 2, padding 0 12, font-weight 600 (SemiBold)
    clock_w = _text_width(clock_txt, "SemiBold") + 26.0
    clock_cx = rx - 4.0 - clock_w / 2.0
    rx -= (4.0 + clock_w + 4.0)

    # group/system: margin-right 4, border 2, padding 0 2
    ppd_w = max(18.0, _text_width("\U000F0F85")) + 22.0
    sys_w = (
        6.0
        + (_text_width("\U000F0EE0 15%") + 18.0)
        + (_text_width(_probe_memory()) + 18.0)
        + (_text_width(_probe_gpu()) + 18.0)
        + ppd_w
        + (_text_width(_probe_battery()) + 18.0)
    )
    rx -= (4.0 + sys_w + 4.0)

    # group/connectivity: margin-right 4, border 2, padding 0 2 (left/right 3px)
    rx -= (4.0 + 3.0)
    items = [
        ("bluetooth", bt_txt),
        ("hotspot", hs_txt),
        ("wifi", net_txt),
        ("volume", pa_txt),
    ]
    out = {"power": power_cx, "calendar": clock_cx}
    for key, txt in items:
        mw = _text_width(txt) + 18.0
        out[key] = rx - mw / 2.0
        rx -= mw
    return out


def resolve_button_key(script_path=None, anchor_key=None):
    name = os.path.splitext(os.path.basename(script_path or sys.argv[0] or ""))[0]
    if name == "ai_usage_popup":
        if anchor_key in ("claude", "codex", "antigravity"):
            return f"ai-{anchor_key}"
        return "ai-all"
    mapping = {
        "wifi_popup": "wifi",
        "bluetooth_popup": "bluetooth",
        "volume_popup": "volume",
        "calendar_popup": "calendar",
        "hotspot_popup": "hotspot",
        "media_popup": "media",
        "power_popup": "power",
        "netspeed_popup": "netspeed",
    }
    return mapping.get(name)


def button_center_x(button_key, screen_w=1920):
    if not button_key:
        return None
    if button_key == "media" or button_key.startswith("ai-"):
        return _left_positions().get(button_key)
    return _right_positions(screen_w).get(button_key)
