"""Warm-start for GRAPHITE bar popups (copied verbatim into each popup dir).

A cold popup costs ~0.2-0.3 s just importing GTK before anything is drawn.
In `--serve` mode the popup process starts at login with GTK already
imported and blocks on a FIFO; a bar click (scripts/popup.sh) writes one
line into it and the popup builds immediately. When the popup closes, the
process re-execs itself in `--serve` mode, so the next click is warm again
(the re-import happens in the background, never while you wait).

Without --serve everything behaves exactly as before (cold start).
"""
import fcntl
import glob
import os
import signal
import sys

RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")


def _name():
    return os.path.splitext(os.path.basename(sys.argv[0]))[0]


def fifo_path(name=None):
    return os.path.join(RUN, f"graphite-{name or _name()}.fifo")


def _is_popup(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"_popup" in f.read()
    except OSError:
        return False


def prepare():
    """Before opening: delete pid files whose process is gone (a reused pid must
    never be signalled) and close every other open popup."""
    own = _name().replace("_", "-") + ".pid"
    for path in glob.glob(os.path.join(RUN, "*-popup.pid")):
        try:
            with open(path) as f:
                pid = int(f.read().strip())
        except (OSError, ValueError):
            continue
        if not _is_popup(pid):
            try:
                os.remove(path)
            except OSError:
                pass
        elif os.path.basename(path) != own:
            try:
                os.kill(pid, signal.SIGUSR1)
            except OSError:
                pass


def serve_or_run(main, prewarm=None):
    """Entry point. --serve: wait (warm) for a trigger, then run main()."""
    if "--serve" not in sys.argv:
        prepare()
        return main()
    name = _name()
    lock = open(os.path.join(RUN, f"graphite-{name}.serve.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return  # another warm instance is already waiting
    # Children of the previous incarnation (GTK's sandboxed bwrap image
    # loaders, pactl ...) survive os.execv but no longer have anyone waiting
    # on them -> reap them now and while idle.
    _INHERITED.update(_children())
    _reap()
    signal.signal(signal.SIGCHLD, lambda *_: _reap())
    path = fifo_path(name)
    if not os.path.exists(path):
        os.mkfifo(path, 0o600)
    _warm_gtk()
    if prewarm:
        try:
            prewarm()
        except Exception:
            pass
    while True:
        with open(path) as f:          # blocks until a click writes
            parts = f.readline().split()
        if parts and parts[0] == "show":
            extra = parts[1:]          # e.g. --fixed from a keyboard shortcut
            break
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)   # GTK/subprocess reap their own again
    _reap()
    os.environ["GRAPHITE_WARM"] = "1"
    sys.argv = [a for a in sys.argv if a != "--serve"] + extra
    prepare()
    main()


def finish():
    """Popup closed: warm processes re-arm themselves, cold ones exit."""
    if os.environ.get("GRAPHITE_WARM") == "1":
        os.environ.pop("GRAPHITE_WARM", None)
        try:
            os.execv(sys.executable, [sys.executable, os.path.abspath(sys.argv[0]), "--serve"])
        except OSError:
            pass
    os._exit(0)


def _warm_gtk():
    """Pay GTK's first-use costs while idle: PyGObject builds each widget
    class's wrapper the first time it is instantiated, and the first
    style/layout pass is the slowest. Build and lay out a throwaway set of the
    same widget types, styled with this popup's stylesheet, in an
    OffscreenWindow (nothing is shown on screen)."""
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, Gdk
        css = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "styles.css")
        provider = Gtk.CssProvider()
        if os.path.exists(css):
            provider.load_from_path(css)
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = Gtk.OffscreenWindow()
        win.get_style_context().add_class("wifi-popup")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.get_style_context().add_class("wifi-popup-panel")
        lb = Gtk.ListBox()
        row = Gtk.ListBoxRow()
        row.add(Gtk.Label(label="warm"))
        lb.add(row)
        rev = Gtk.Revealer()
        rev.add(Gtk.Entry())
        for w in (Gtk.Label(label="warm"), Gtk.Button(label="warm"), Gtk.Switch(), lb, rev,
                  Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1),
                  Gtk.Spinner(), Gtk.LevelBar(), Gtk.Grid(), Gtk.ScrolledWindow(), Gtk.Separator()):
            box.pack_start(w, False, False, 0)
        win.add(box)
        win.show_all()
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        win.destroy()
        Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), provider)
    except Exception:
        pass


# Only orphans nobody else waits for: GTK's sandboxed image loaders and a
# popup's own helpers from before the re-exec. NOT everything - the hotspot
# prefetch thread runs nmcli/iw via subprocess, which must get its own exit codes.
_ORPHANS = ("bwrap", "glycin", "pactl", "pkill")
# children that already exist when this image starts were spawned by the
# previous incarnation (e.g. an nmcli caught mid-refresh by the re-exec)
_INHERITED = set()


def _children():
    import glob as _glob
    pids = []
    for path in _glob.glob(f"/proc/{os.getpid()}/task/*/children"):
        try:
            pids += open(path).read().split()
        except OSError:
            pass
    return pids


def _reap():
    """waitpid() exited children whose name marks them as orphans."""
    for pid in _children():
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read()
            comm = stat[stat.index("(") + 1:stat.rindex(")")]
            state = stat[stat.rindex(")") + 2]
            if state == "Z" and (comm.startswith(_ORPHANS) or pid in _INHERITED):
                os.waitpid(int(pid), os.WNOHANG)
                _INHERITED.discard(pid)
        except (OSError, ValueError, ChildProcessError):
            continue
