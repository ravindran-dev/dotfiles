#!/usr/bin/env bash
# GRAPHITE system-level battery tuning installer (run once with sudo).
# - Installs graphite-powerd: turbo / audio sleep / CoolerControl follow the
#   power profile (power-saver saves, balanced/performance are normal)
# - Enables runtime PM across PCI and I2C devices
# - Moves SDDM greeter to Intel-only kwin_wayland so root Xorg stops holding
#   the NVIDIA RTX 4050 awake (~4 W idle savings)
set -euo pipefail

if ((EUID != 0)); then
  echo "Run as root: sudo $0" >&2
  exit 1
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
helpers="$("$REPO/rust/dmon-root/build.sh")"

# Runtime PM only. Turbo / writeback are NOT set from udev: matching any
# power_supply with online=0 also caught the idle USB-C port, which left turbo
# off on AC. graphite-powerd sets them from the power profile instead.
cat <<'EOF' > /etc/udev/rules.d/99-graphite-power.rules
# Enable runtime PM on PCI/I2C devices
ACTION=="add", SUBSYSTEM=="pci", TEST=="power/control", ATTR{power/control}="auto"
ACTION=="add", SUBSYSTEM=="i2c", TEST=="power/control", ATTR{power/control}="auto"
EOF

install -Dm755 "$helpers/graphite-powerd" /usr/local/bin/graphite-powerd
install -Dm644 "$REPO/system/graphite-powerd.service" /etc/systemd/system/graphite-powerd.service
systemctl daemon-reload
systemctl enable graphite-powerd.service
systemctl restart graphite-powerd.service

if command -v kwin_wayland >/dev/null 2>&1; then
  cat <<'EOF' > /usr/local/bin/sddm-kwin-igpu
#!/bin/sh
igpu="$(readlink -f /dev/dri/by-path/pci-0000:00:02.0-card 2>/dev/null)"
[ -n "$igpu" ] && export KWIN_DRM_DEVICES="$igpu"
exec kwin_wayland "$@"
EOF
  chmod 755 /usr/local/bin/sddm-kwin-igpu

  mkdir -p /etc/sddm.conf.d
  cat <<'EOF' > /etc/sddm.conf.d/10-wayland-greeter.conf
[General]
DisplayServer=wayland
GreeterEnvironment=QT_WAYLAND_DISABLE_WINDOWDECORATION=1

[Wayland]
CompositorCommand=/usr/local/bin/sddm-kwin-igpu --drm --no-lockscreen --no-global-shortcuts --locale1
EOF
fi

udevadm control --reload-rules
udevadm trigger --action=add --subsystem-match=pci

echo "Installed graphite-powerd, runtime-PM udev rules and SDDM Wayland iGPU greeter."
echo "Reboot (or restart sddm) to free the NVIDIA dGPU from root Xorg."
