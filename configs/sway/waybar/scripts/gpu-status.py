#!/usr/bin/env python3
"""Waybar custom/gpu - NVIDIA dGPU state without waking it.

Reads the PCI runtime-PM status from sysfs first; nvidia-smi is only called
when the GPU is already awake, so polling never keeps it out of RTD3 sleep.
"""
import json
import os
import subprocess

PCI = "/sys/bus/pci/devices/0000:01:00.0/power/runtime_status"
ICON = "\U000F08AE"  # 󰢮 nf-md-expansion_card


def out(text, cls, tooltip):
    try:
        run = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        with open(os.path.join(run, "graphite-bar-gpu.txt"), "w", encoding="utf-8") as cf:
            cf.write(f"{ICON} {text}")
    except OSError:
        pass
    icon = f"<span color='#cfcfd2'>{ICON}</span>"
    print(json.dumps({"text": f"{icon} {text}", "class": cls, "tooltip": tooltip}))


try:
    state = open(PCI).read().strip()
except OSError:
    out("n/a", "missing", "NVIDIA dGPU not found")
    raise SystemExit

if state != "active":
    out("sleep", "suspended", "RTX dGPU powered down (RTD3)\nRun apps on it: nvidia-offload <cmd> or $mod+g")
    raise SystemExit

def frugal():
    """True on battery or in power-saver: each nvidia-smi call restarts the
    dGPU's idle timer, so polling it could keep it from ever suspending."""
    run = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if os.path.exists(os.path.join(run, "graphite-saver")):
        return True
    try:
        return open("/sys/class/power_supply/ADP1/online").read().strip() == "0"
    except OSError:
        return False


if frugal():
    out("on", "active", "RTX awake (not polled on battery, so it can go to sleep)")
    raise SystemExit

try:
    q = subprocess.run(
        ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu,power.draw,memory.used,memory.total,pstate",
         "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4).stdout.strip()
    util, temp, power, mused, mtotal, pstate = [x.strip() for x in q.split(",")]
    apps = subprocess.run(["nvidia-smi", "--query-compute-apps=process_name,used_memory", "--format=csv,noheader"],
                          capture_output=True, text=True, timeout=4).stdout.strip()
    gfx = subprocess.run(["nvidia-smi"], capture_output=True, text=True, timeout=4).stdout
    procs = [l.split()[-3] for l in gfx.splitlines() if l.startswith("|") and (" G " in l or " C+G " in l)]
    tip = (f"RTX awake · {pstate}\nutil {util}%  ·  {temp}°C  ·  {power} W\nVRAM {mused}/{mtotal} MiB"
           + (f"\n\ncompute:\n{apps}" if apps else "")
           + ("\n\nholding GPU:\n" + "\n".join(sorted(set(procs))) if procs else ""))
    cls = "busy" if float(util or 0) >= 30 else "active"
    out(f"{int(util)}% {temp}°", cls, tip)
except Exception as e:  # nvidia-smi missing / timed out
    out("on", "active", f"RTX awake (nvidia-smi: {e})")
