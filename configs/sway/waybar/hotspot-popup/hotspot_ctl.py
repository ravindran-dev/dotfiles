"""Hotspot start/stop + client controls that keep this laptop online.

The Wi-Fi chip (iwlwifi) allows one client + one AP at once, on ONE shared
channel, and only on channels where it may initiate radiation (no "No IR").
So:
  * client connected on an AP-capable channel + helper installed
      -> concurrent mode: AP on a virtual `ap0` interface, same channel;
         the laptop stays online.
  * client connected on a No-IR channel (e.g. 5 GHz ch 36)
      -> starting would take over wlo1 and drop the internet: callers must
         ask first (plan()["disconnects"] is True).
  * not connected -> single-interface hotspot on wlo1, as before.
Root work goes through pkexec: starting an AP asks for a password; stopping
and client controls don't.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

HELPER = "/usr/local/bin/graphite-hotspot-helper"      # no password
AP_HELPER = "/usr/local/bin/graphite-hotspot-ap"       # asks for one
RUN_DIR = Path("/run/graphite-hotspot")
BAD_CHANNELS = Path.home() / ".local/share/waybar-hotspot/no-concurrent-channels.json"
POLICY = "/usr/share/polkit-1/actions/org.graphite.hotspot.policy"
PARENT = "wlo1"
VIF = "ap0"
PAUSED_FILE = Path.home() / ".local/share/waybar-hotspot/paused.json"
# the Wi-Fi connection the hotspot displaced (single-interface mode), so stop
# can bring exactly that one back
RESUME_FILE = Path(f"/run/user/{os.getuid()}/hotspot-resume-connection")


def run(*cmd, check=True, timeout=30, input=None):
    p = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, input=input)
    if check and p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip() or f"{cmd[0]} failed")
    return p.stdout.strip()


def set_psk(profile, psk):
    """Store a new passphrase without putting it in a process argument list."""
    import gi
    gi.require_version("NM", "1.0")
    from gi.repository import NM
    client = NM.Client.new(None)       # must outlive conn, or the object is dropped
    conn = client.get_connection_by_id(profile)
    security = conn and conn.get_setting_wireless_security()
    if not security:
        raise RuntimeError(f"No secured connection named {profile}")
    security.set_property(NM.SETTING_WIRELESS_SECURITY_PSK, psk)
    if not conn.verify():
        raise RuntimeError("NetworkManager rejected the passphrase")
    conn.commit_changes(True, None)


def helper_ready():
    return os.access(HELPER, os.X_OK) and os.access(AP_HELPER, os.X_OK) and os.path.exists(POLICY)


def helper(*args):
    if not helper_ready():
        raise RuntimeError("Hotspot helper not installed (run: sudo ~/swayfx/install-root.sh)")
    return run("pkexec", HELPER, *args)


def start_ap(psk, *args):
    if not helper_ready():
        raise RuntimeError("Hotspot helper not installed (run: sudo ~/swayfx/install-root.sh)")
    # long timeout: the user may be typing their password
    return run("pkexec", AP_HELPER, "ap-start", *args, input=psk + "\n", timeout=120)


def iface_exists(name):
    return os.path.exists(f"/sys/class/net/{name}")


def client_link():
    """{'ssid','freq','channel'} of the laptop's own Wi-Fi connection, or None."""
    out = run("iw", "dev", PARENT, "link", check=False)
    if not out or out.startswith("Not connected"):
        return None
    ssid = re.search(r"SSID: (.+)", out)
    freq = re.search(r"freq: (\d+)", out)
    if not freq:
        return None
    f = int(freq.group(1))
    ch = (f - 2407) // 5 if f < 3000 else (f - 5000) // 5
    return {"ssid": ssid.group(1) if ssid else "", "freq": f, "channel": ch}


def _ir_concurrent(freq):
    """Does the chip's own regulatory domain mark `freq` IR-CONCURRENT
    (transmitting allowed while a client link shares the channel)?"""
    out = run("iw", "reg", "get", check=False)
    phy = out.split("(self-managed)", 1)[-1] if "(self-managed)" in out else out
    for lo, hi, flags in re.findall(r"\((\d+) - (\d+) @[^)]*\)[^\n]*?((?:, [A-Z0-9-]+)*)\n", phy):
        if int(lo) + 10 <= freq <= int(hi) - 10 and "IR-CONCURRENT" in flags:
            return True
    return False


def _known_bad():
    try:
        return set(json.loads(BAD_CHANNELS.read_text()))
    except (OSError, ValueError):
        return set()


def _mark_bad(freq):
    BAD_CHANNELS.parent.mkdir(parents=True, exist_ok=True)
    BAD_CHANNELS.write_text(json.dumps(sorted(_known_bad() | {freq})))


def ap_allowed(freq, concurrent=False):
    """May this chip start an AP on `freq`? Plain channels: no 'No IR' /
    disabled / radar. With a client link on the same channel (`concurrent`),
    'No IR' is lifted where the regdomain says IR-CONCURRENT - unless the
    kernel already refused it once on this machine."""
    out = run("iw", "phy", "phy0", "channels", check=False)
    block = re.search(rf"\* {freq} MHz.*?(?=\n\s*\* \d+ MHz|\Z)", out, re.S)
    if not block:
        return False
    text = block.group(0)
    if any(flag in text for flag in ("Disabled", "Radar detection")):
        return False
    if "No IR" not in text:
        return True
    return concurrent and _ir_concurrent(freq) and freq not in _known_bad()


def hostapd_ready():
    return any(os.access(os.path.join(d, "hostapd"), os.X_OK) for d in ("/usr/bin", "/usr/sbin"))


def concurrent_active():
    return (RUN_DIR / "active").exists()


def is_active(hs):
    return concurrent_active() or (hs.exists() and hs.active())


def other_uplink():
    """A default route that is NOT the Wi-Fi card (Ethernet, USB tether ...).
    With one, taking wlo1 over for the hotspot doesn't cut the internet."""
    out = run("ip", "route", "show", "default", check=False)
    for line in out.splitlines():
        m = re.search(r"\bdev (\S+)", line)
        if m and m.group(1) not in (PARENT, VIF):
            return m.group(1)
    return None


def alt_network(link):
    """A SAVED Wi-Fi network in range whose channel CAN host a hotspot next to
    it (2.4 GHz, or 5 GHz without No-IR) - e.g. the same router's 2.4 GHz SSID
    when its 5 GHz channel is locked to a No-IR one. Best signal wins."""
    saved = {}
    for line in run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", check=False).splitlines():
        name, _, typ = line.rpartition(":")
        if typ == "802-11-wireless" and name and name != "Waybar-Hotspot":
            ssid = run("nmcli", "-g", "802-11-wireless.ssid,802-11-wireless.mode",
                       "connection", "show", name, check=False).splitlines()
            if len(ssid) >= 2 and ssid[1] in ("", "infrastructure"):
                saved[ssid[0]] = name
    best = None
    for line in run("nmcli", "-t", "-f", "SSID,FREQ,SIGNAL", "device", "wifi", "list",
                    "--rescan", "auto", check=False).splitlines():
        parts = line.replace("\\:", "\0").split(":")
        if len(parts) < 3:
            continue
        ssid = parts[0].replace("\0", ":")
        try:
            freq = int(parts[1].split()[0])
            signal = int(parts[2])
        except ValueError:
            continue
        if ssid in saved and ssid != (link or {}).get("ssid") and ap_allowed(freq) \
                and (best is None or signal > best["signal"]):
            best = {"conn": saved[ssid], "ssid": ssid, "freq": freq, "signal": signal}
    return best


def plan():
    """What starting the hotspot would do right now."""
    link = client_link()
    if not link:
        return {"mode": "single", "disconnects": False, "link": None, "reason": ""}
    uplink = other_uplink()
    if not ap_allowed(link["freq"], concurrent=True) and uplink:
        # Wi-Fi can't share alongside, but the laptop stays online via uplink
        return {"mode": "single", "disconnects": False, "link": link, "reason": "", "uplink": uplink}
    if not ap_allowed(link["freq"], concurrent=True):
        band = "5 GHz" if link["freq"] > 3000 else "2.4 GHz"
        return {"mode": "single", "disconnects": True, "link": link,
                "alt": alt_network(link) if helper_ready() and hostapd_ready() else None,
                "reason": (f"{link['ssid']} is on {band} channel {link['channel']}, where this Wi-Fi chip "
                           f"can't host a hotspot at the same time."
                           + (" Set the router's 5 GHz channel to 149-161 to share on 5G and stay online."
                              if link["freq"] > 3000 else ""))}
    if not helper_ready() or not hostapd_ready():
        return {"mode": "single", "disconnects": True, "link": link,
                "reason": "Install hostapd and the hotspot helper to keep Wi-Fi connected while sharing."}
    return {"mode": "concurrent", "disconnects": False, "link": link, "reason": ""}


def _nm(*args, check=True):
    return run("nmcli", "--wait", "20", *args, check=check)


def start(hs, allow_disconnect=False, via_alt=False):
    """Start the hotspot. Returns the plan used. hs = hotspot.py module.
    via_alt: first move the laptop to plan()["alt"] (a saved network on a
    shareable channel), share next to it, and go back on stop()."""
    if via_alt:
        p0 = plan()
        alt, link = p0.get("alt"), p0.get("link")
        if not alt:
            raise RuntimeError("No saved network on a shareable channel is in range.")
        if link:
            RESUME_FILE.write_text(_nm("-g", "GENERAL.CONNECTION", "device", "show", PARENT,
                                       check=False).strip() or link["ssid"])
        _nm("connection", "up", "id", alt["conn"])
        for _ in range(40):                       # wait for the new link to settle
            if (client_link() or {}).get("ssid") == alt["ssid"]:
                break
            time.sleep(0.25)
    p = plan()
    if p["disconnects"] and not allow_disconnect:
        raise PermissionError(p["reason"])
    hs.ensure()
    if p["mode"] == "concurrent":
        link = p["link"]
        ssid = _nm("-g", "802-11-wireless.ssid", "connection", "show", hs.PROFILE)
        psk = _nm("--show-secrets", "-g", "802-11-wireless-security.psk", "connection", "show", hs.PROFILE)
        try:
            start_ap(psk, VIF, PARENT, str(link["channel"]), ssid.encode().hex())
        except RuntimeError as e:
            if "hostapd failed" in str(e):
                _mark_bad(link["freq"])   # kernel refused an AP here - never retry silently
                raise RuntimeError(f"Channel {link['channel']} can't host a hotspot next to "
                                   f"{link['ssid']} (hostapd: NO-IR). Router on 5 GHz channel "
                                   f"149-161 fixes this; or turn it on again for single mode.") from e
            raise
        for mac in paused():
            try:
                helper("block", mac)
            except RuntimeError:
                pass
        return p
    else:
        # remember which client connection wlo1 is on before the AP takes it
        current = _nm("-g", "GENERAL.CONNECTION", "device", "show", PARENT, check=False).strip()
        if current and current != hs.PROFILE:
            RESUME_FILE.write_text(current)
        _nm("connection", "modify", hs.PROFILE,
            "connection.interface-name", PARENT,
            "802-11-wireless.band", "bg", "802-11-wireless.channel", "6")
    _nm("connection", "up", hs.PROFILE)
    for mac in paused():   # re-apply pauses (nft state doesn't survive reboot)
        try:
            helper("block", mac)
        except RuntimeError:
            pass
    return p


def stop(hs):
    if concurrent_active():
        helper("ap-stop")
        try:
            resume = RESUME_FILE.read_text().strip()
        except OSError:
            resume = ""
        RESUME_FILE.unlink(missing_ok=True)
        current = (client_link() or {}).get("ssid")
        if resume and resume != current:
            # we moved to the 2.4 GHz network to share - go back (background)
            subprocess.Popen(["nmcli", "connection", "up", "id", resume],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return resume
        return ""
    return _stop_single(hs)


def _stop_single(hs):
    """Stop sharing and bring the laptop's own Wi-Fi back.

    NOT `nmcli device connect wlo1`: that re-activates the device's LAST-USED
    connection - the hotspot itself - so stopping restarted it (seen in the
    NetworkManager log: down at 16:01:07.00, hotspot up again 80 ms later)."""
    _nm("connection", "down", hs.PROFILE, check=False)
    if iface_exists(VIF) and helper_ready():
        helper("vif-del", VIF)
    resume = ""
    if not client_link():
        try:
            resume = RESUME_FILE.read_text().strip()
        except OSError:
            resume = ""
        if resume:
            # background: the switch returns now, Wi-Fi reassociates in a few s
            subprocess.Popen(["nmcli", "connection", "up", "id", resume],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        # otherwise NetworkManager autoconnects the best saved network itself
    RESUME_FILE.unlink(missing_ok=True)
    return resume if not client_link() else ""


def ap_iface(hs):
    return VIF if iface_exists(VIF) else hs.hotspot_interface()


# ---- per-client controls -------------------------------------------------
def paused():
    try:
        return set(json.loads(PAUSED_FILE.read_text()))
    except (OSError, ValueError):
        return set()


def _save_paused(macs):
    PAUSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    PAUSED_FILE.write_text(json.dumps(sorted(macs), indent=2) + "\n")


def pause(mac):
    helper("block", mac)
    _save_paused(paused() | {mac})


def resume(mac):
    helper("unblock", mac)
    _save_paused(paused() - {mac})


def kick(hs, mac):
    helper("kick", ap_iface(hs), mac)
