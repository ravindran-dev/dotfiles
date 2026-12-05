"""
NetworkManager access via libnm's GObject introspection binding.

Everything here is signal-driven: NM.Client and NM.DeviceWifi emit GObject
signals over the same GLib main loop Gtk.main() already pumps, so there is
no polling anywhere in this module - device/AP/connection changes reach the
UI the moment NetworkManager's own D-Bus signals fire.
"""
import subprocess
import threading

import gi

gi.require_version("NM", "1.0")
from gi.repository import NM, GLib, GObject

HOTSPOT_CON_NAME = "Waybar-Hotspot"   # shared with the hotspot popup / hotspot.py

# Shared hotspot backend (same profile + start/stop logic as the bar's hotspot
# popup): keeps the laptop online in concurrent client+AP mode when the
# channel allows, and refuses to silently cut Wi-Fi otherwise.
import importlib.util as _ilu
import os as _os
_WAYBAR = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))


def _load(name, path):
    spec = _ilu.spec_from_file_location(name, path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    _hs = _load("hotspot_backend", _os.path.join(_WAYBAR, "scripts", "hotspot.py"))
    _hctl = _load("hotspot_ctl", _os.path.join(_WAYBAR, "hotspot-popup", "hotspot_ctl.py"))
except Exception:  # popup still works for plain Wi-Fi without the hotspot suite
    _hs = _hctl = None

DISCONNECT_PREFIX = "DISCONNECT:"


def _ssid_to_str(ap):
    ssid = ap.get_ssid()
    if ssid is None:
        return ""
    return NM.utils_ssid_to_utf8(ssid.get_data())


# These GI enum names start with a digit ("80211ApFlags"), which isn't a
# legal Python attribute-access token - getattr() is the only way to reach them.
_ApFlags = getattr(NM, "80211ApFlags")
_ApSecurityFlags = getattr(NM, "80211ApSecurityFlags")


def _security_label(ap):
    wpa = ap.get_wpa_flags()
    rsn = ap.get_rsn_flags()
    if not wpa and not rsn:
        flags = ap.get_flags()
        if flags & _ApFlags.PRIVACY:
            return "WEP"
        return ""
    if rsn & _ApSecurityFlags.KEY_MGMT_SAE:
        return "WPA3"
    if rsn:
        return "WPA2"
    return "WPA"


class Network(GObject.Object):
    """Emits 'changed' whenever anything the popup cares about changes."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.client = NM.Client.new(None)
        self._wifi_dev = None
        for dev in self.client.get_devices():
            if dev.get_device_type() == NM.DeviceType.WIFI:
                self._wifi_dev = dev
                break

        self.client.connect("notify::wireless-enabled", self._emit)
        self.client.connect("notify::active-connections", self._emit)
        self.client.connect("connection-added", self._emit)
        self.client.connect("connection-removed", self._emit)
        if self._wifi_dev:
            self._wifi_dev.connect("access-point-added", self._emit)
            self._wifi_dev.connect("access-point-removed", self._emit)
            self._wifi_dev.connect("notify::active-access-point", self._emit)
            self._wifi_dev.connect("state-changed", self._emit)

    def _emit(self, *_a):
        self.emit("changed")

    # ---- state -----------------------------------------------------

    def has_wifi_device(self):
        return self._wifi_dev is not None

    def is_enabled(self):
        return bool(self.client.wireless_get_enabled())

    def set_enabled(self, enabled):
        self.client.wireless_set_enabled(enabled)

    def request_scan(self):
        if not self._wifi_dev:
            return
        try:
            self._wifi_dev.request_scan_async(None, lambda *_: None)
        except Exception:
            pass

    def _active_ap(self):
        if not self._wifi_dev:
            return None
        return self._wifi_dev.get_active_access_point()

    def active_ssid(self):
        ap = self._active_ap()
        return _ssid_to_str(ap) if ap else None

    def active_ip4(self):
        if not self._wifi_dev:
            return None
        cfg = self._wifi_dev.get_ip4_config()
        if not cfg:
            return None
        addrs = cfg.get_addresses()
        if not addrs:
            return None
        return addrs[0].get_address()

    def _saved_ssids(self):
        names = set()
        for c in self.client.get_connections():
            s = c.get_setting_wireless()
            if s:
                ssid = s.get_ssid()
                if ssid:
                    names.add(NM.utils_ssid_to_utf8(ssid.get_data()))
        return names

    def get_networks(self):
        """Returns a de-duplicated, signal-sorted list of nearby networks."""
        if not self._wifi_dev:
            return []
        saved = self._saved_ssids()
        active_ssid = self.active_ssid()
        seen = {}
        for ap in self._wifi_dev.get_access_points():
            ssid = _ssid_to_str(ap)
            if not ssid:
                continue
            strength = ap.get_strength()
            existing = seen.get(ssid)
            if existing and existing["strength"] >= strength:
                continue
            seen[ssid] = {
                "ssid": ssid,
                "strength": strength,
                "security": _security_label(ap),
                "in_use": ssid == active_ssid,
                "saved": ssid in saved,
            }
        nets = list(seen.values())
        nets.sort(key=lambda n: (-n["in_use"], -n["strength"]))
        return nets

    # ---- actions -----------------------------------------------------

    def connect_to(self, ssid, password, on_done):
        """on_done(ok: bool, error: str|None)"""
        saved = ssid in self._saved_ssids()
        if saved:
            conn = None
            for c in self.client.get_connections():
                s = c.get_setting_wireless()
                if s and s.get_ssid() and NM.utils_ssid_to_utf8(s.get_ssid().get_data()) == ssid:
                    conn = c
                    break

            def _cb(client, res, _u=None):
                try:
                    active = client.activate_connection_finish(res)
                except GLib.Error as e:
                    on_done(False, e.message)
                    return
                self._await_activation(active, on_done, forget=False)

            self.client.activate_connection_async(conn, self._wifi_dev, None, None, _cb)
            return

        ap = None
        for a in self._wifi_dev.get_access_points():
            if _ssid_to_str(a) == ssid:
                ap = a
                break

        conn = NM.SimpleConnection.new()
        s_con = NM.SettingConnection.new()
        s_con.set_property(NM.SETTING_CONNECTION_ID, ssid)
        s_con.set_property(NM.SETTING_CONNECTION_TYPE, "802-11-wireless")
        conn.add_setting(s_con)

        s_wifi = NM.SettingWireless.new()
        s_wifi.set_property(NM.SETTING_WIRELESS_SSID, GLib.Bytes.new(ssid.encode("utf-8")))
        conn.add_setting(s_wifi)

        label = _security_label(ap) if ap else ""
        if label:
            flags = ap.get_rsn_flags() | ap.get_wpa_flags()
            if flags & _ApSecurityFlags.KEY_MGMT_PSK:
                key_mgmt = "wpa-psk"
            elif flags & _ApSecurityFlags.KEY_MGMT_SAE:
                key_mgmt = "sae"                        # WPA3-only
            else:
                on_done(False, "This network type needs Wi-Fi Settings")
                return
            s_sec = NM.SettingWirelessSecurity.new()
            s_sec.set_property(NM.SETTING_WIRELESS_SECURITY_KEY_MGMT, key_mgmt)
            s_sec.set_property(NM.SETTING_WIRELESS_SECURITY_PSK, password or "")
            conn.add_setting(s_sec)

        def _cb(client, res, _u=None):
            try:
                active = client.add_and_activate_connection_finish(res)
            except GLib.Error as e:
                on_done(False, e.message)
                return
            self._await_activation(active, on_done)

        self.client.add_and_activate_connection_async(
            conn, self._wifi_dev, ap.get_path() if ap else None, None, _cb
        )

    def _await_activation(self, active, on_done, forget=True):
        """"Started" is not "connected": wait for the result. A new profile is
        dropped on failure so a wrong password isn't remembered; saved ones
        (forget=False) are kept."""
        finished = []

        def finish(ok, err=None):
            if finished:
                return
            finished.append(True)
            profile = active.get_connection()
            if not ok and forget and profile:
                profile.delete_async(None, lambda *_: None)
            on_done(ok, err)

        def check(*_a):
            state = active.get_state()
            if state == NM.ActiveConnectionState.ACTIVATED:
                finish(True)
            elif state == NM.ActiveConnectionState.DEACTIVATED:
                finish(False, "Couldn't connect - check the password")

        active.connect("notify::state", check)
        GLib.timeout_add_seconds(45, lambda: (finish(False, "Connection timed out"), False)[1])
        check()

    def disconnect(self):
        if self._wifi_dev:
            self._wifi_dev.disconnect_async(None, lambda *_: None)

    def forget(self, ssid):
        for c in self.client.get_connections():
            s = c.get_setting_wireless()
            if s and s.get_ssid() and NM.utils_ssid_to_utf8(s.get_ssid().get_data()) == ssid:
                c.delete_async(None, lambda *_: None)

    # ---- hotspot -----------------------------------------------------
    #
    # Deliberately shells out to `nmcli device wifi hotspot` here rather than
    # building the NM.SimpleConnection by hand like connect_to() does: a
    # working hotspot needs AP mode *and* ipv4.method=shared (NAT + DHCP
    # server, so connected devices actually get internet through whatever
    # else is online - confirmed this system's ethernet holds the real
    # default route) *and* correct WPA2 AP-mode security settings all
    # agreeing with each other. nmcli's hotspot command is the well-tested,
    # purpose-built tool for getting that exact combination right - hand-
    # rolling it via raw D-Bus risks a subtly wrong setting (e.g. forgetting
    # "shared") that looks like it worked but leaves clients with no
    # internet. Runs in a background thread (nmcli blocks for a few seconds
    # while the connection activates) so the GTK main loop never stalls.

    def is_hotspot_active(self):
        # by profile, not by wlo1: in concurrent mode the AP runs on ap0
        if _hctl and _hctl.concurrent_active():   # hostapd mode (Wi-Fi stays connected)
            return True
        return any(ac.get_id() == HOTSPOT_CON_NAME for ac in self.client.get_active_connections())

    def _run_nmcli_async(self, args, on_done):
        def _run():
            try:
                subprocess.run(args, check=True, capture_output=True, text=True, timeout=20)
                ok, err = True, None
            except subprocess.CalledProcessError as e:
                ok, err = False, (e.stderr or "").strip() or "nmcli failed"
            except Exception as e:
                ok, err = False, str(e)
            if on_done:
                GLib.idle_add(on_done, ok, err)

        threading.Thread(target=_run, daemon=True).start()

    def _run_py_async(self, fn, on_done):
        def _run():
            try:
                fn()
                ok, err = True, None
            except PermissionError as e:   # starting would disconnect this laptop
                ok, err = False, DISCONNECT_PREFIX + str(e)
            except Exception as e:
                ok, err = False, str(e) or "Hotspot action failed"
            if on_done:
                GLib.idle_add(on_done, ok, err)
        threading.Thread(target=_run, daemon=True).start()

    def start_hotspot(self, ssid, password, on_done=None):
        """First-time setup: create the shared profile, set name/password,
        then start through the shared (Wi-Fi-preserving) path."""
        if not _hctl:
            if on_done:
                on_done(False, "Hotspot suite not installed")
            return

        def work():
            _hs.ensure()
            _hs.nm("connection", "modify", HOTSPOT_CON_NAME, "802-11-wireless.ssid", ssid)
            _hctl.set_psk(HOTSPOT_CON_NAME, password)
            _hctl.start(_hs)
        self._run_py_async(work, on_done)

    def stop_hotspot(self, on_done=None):
        if not _hctl:
            self._run_nmcli_async(["nmcli", "connection", "down", HOTSPOT_CON_NAME], on_done)
            return
        self._run_py_async(lambda: _hctl.stop(_hs), on_done)

    def update_hotspot(self, ssid, password, on_done=None):
        """Edits the name/password of the already-saved Hotspot profile in
        place via `nmcli connection modify`, rather than recreating it
        through start_hotspot()'s `nmcli device wifi hotspot` path - that
        command is for first-time creation and isn't guaranteed to update
        an existing same-named profile cleanly. If the hotspot is currently
        active, reactivates it afterward so already-connected devices (and
        the popup's own "Sharing internet as ..." state) actually reflect
        the new password immediately instead of it silently only applying
        on the next manual toggle."""
        was_active = self.is_hotspot_active()
        concurrent = bool(_hctl and _hctl.concurrent_active())

        def _after_modify(ok, err):
            if not ok or not was_active:
                if on_done:
                    on_done(ok, err)
                return
            if concurrent:      # `connection up` would take wlo1 and drop Wi-Fi
                self._run_py_async(lambda: (_hctl.stop(_hs), _hctl.start(_hs)), on_done)
                return
            self._run_nmcli_async(["nmcli", "connection", "up", HOTSPOT_CON_NAME], on_done)

        def modify():
            subprocess.run(["nmcli", "connection", "modify", HOTSPOT_CON_NAME, "802-11-wireless.ssid", ssid],
                           check=True, capture_output=True, timeout=20)
            if _hctl:
                _hctl.set_psk(HOTSPOT_CON_NAME, password)
            else:
                raise RuntimeError("Hotspot suite not installed")
        self._run_py_async(modify, _after_modify)

    def has_saved_hotspot(self):
        return self.client.get_connection_by_id(HOTSPOT_CON_NAME) is not None

    def get_saved_hotspot_ssid(self):
        """SSID of the saved Hotspot profile, whether or not it's active
        right now - lets the UI show/reuse the last-configured name instead
        of always defaulting back to the hostname."""
        conn = self.client.get_connection_by_id(HOTSPOT_CON_NAME)
        if not conn:
            return None
        s = conn.get_setting_wireless()
        if not s or not s.get_ssid():
            return None
        return NM.utils_ssid_to_utf8(s.get_ssid().get_data())

    def activate_saved_hotspot(self, on_done=None):
        """Repeat use: start the shared profile through the shared path."""
        if not _hctl:
            self._run_nmcli_async(["nmcli", "connection", "up", HOTSPOT_CON_NAME], on_done)
            return
        self._run_py_async(lambda: _hctl.start(_hs), on_done)

    def _run_nmcli_output_async(self, args, on_done):
        """Like _run_nmcli_async, but hands back stdout on success instead
        of just True/False - _run_nmcli_async's subprocess.run() call
        doesn't even keep its own result, only used for pass/fail state
        changes so far, not reads."""
        def _run():
            try:
                result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=10)
                ok, output = True, result.stdout
            except Exception:
                ok, output = False, None
            GLib.idle_add(on_done, ok, output)

        threading.Thread(target=_run, daemon=True).start()

    def get_saved_hotspot_password(self, on_done):
        """on_done(password: str|None). The popup only holds the hotspot
        password in memory for the process that originally set it up
        (typed by the user or randomly generated) - reopening the popup, or
        needing to type it into a second device, has no way to see it again
        otherwise. NetworkManager still has it: psk-flags=0 means it's
        stored in the system connection, readable by the owning user
        without a secrets-agent prompt - confirmed live via
        `nmcli --show-secrets connection show Hotspot`."""
        def _cb(ok, output):
            on_done(output.strip() if ok and output else None)

        self._run_nmcli_output_async(
            ["nmcli", "-s", "-g", "802-11-wireless-security.psk",
             "connection", "show", HOTSPOT_CON_NAME],
            _cb,
        )
