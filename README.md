# Arch Linux Dotfiles & Workstation Environment

My workstation configuration: the **Dmon Desktop** (Sway / SwayFX + Waybar), Zsh, Kitty, and automated provisioning.

> The desktop is developed in [ravindran-dev/Dmon](https://github.com/ravindran-dev/Dmon), which is the source of truth. `configs/sway/` and `configs/dmon/` here are a snapshot of what is deployed on my machine, so you can read or copy the configuration without building the whole project.

[![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=for-the-badge&logo=arch-linux&logoColor=white)](https://archlinux.org)
[![Sway](https://img.shields.io/badge/Sway-68751C?style=for-the-badge&logo=wayland&logoColor=white)](https://swaywm.org)
[![Waybar](https://img.shields.io/badge/Waybar-2E3440?style=for-the-badge&logo=linux&logoColor=white)](https://github.com/Alexays/Waybar)
[![Zsh](https://img.shields.io/badge/Zsh-F15A24?style=for-the-badge&logo=gnu-bash&logoColor=white)](https://www.zsh.org)
[![Kitty](https://img.shields.io/badge/Kitty-111111?style=for-the-badge&logo=kitty&logoColor=white)](https://sw.kovidgoyal.net/kitty/)
[![Python](https://img.shields.io/badge/Python_3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge)](LICENSE)

---

## Table of Contents

- [Overview](#overview)
- [Repository Structure](#repository-structure)
- [Modules & Configuration](#modules--configuration)
  - [Dmon Desktop (`configs/sway/`, `configs/dmon/`)](#0-dmon-desktop-configssway-configsdmon)
  - [Wi-Fi Hotspot Suite (`hotspot/`)](#1-wi-fi-hotspot-suite-hotspot)
  - [OpenWhispr Voice Dictation Integration (`openwhispr/`)](#2-openwhispr-voice-dictation-integration-openwhispr)
  - [Zsh Shell Environment (`zsh/`)](#3-zsh-shell-environment-zsh)
  - [Kitty Terminal & Fastfetch (`configs/`)](#4-kitty-terminal--fastfetch-configs)
  - [Automated System Setup (`autosetup.sh`)](#5-automated-system-setup-autosetupsh)
  - [Terminal ChatGPT Assistant (`chat.py`)](#6-terminal-chatgpt-assistant-chatpy)
- [Installation & Setup](#installation--setup)
- [Keybindings Reference](#keybindings-reference)
- [Author & Connect](#author--connect)
- [License](#license)

---

## Overview

This repository maintains a streamlined, production-grade Arch Linux development setup. It focuses on clean typography, keyboard-driven navigation, low latency, and deterministic system provisioning.

- **Automated Workstation Setup**: End-to-end bootstrapping script (`autosetup.sh`) for Arch Linux, Ubuntu, and Debian.
- **Integrated Hotspot Manager**: Standalone Rofi UI and NetworkManager automation with hardened WPA2-AES security, Protected Management Frames (802.11w), client tracking, and Waybar integration.
- **Dmon Desktop**: Sway/SwayFX desktop with a single token-driven theme system (7 themes), a Waybar panel with themed popups (hub, launcher, clipboard, media, network, power, notifications), Dmon Lock, mako notifications, window-drag drop zones, AI usage monitors (Claude Code, Codex, Antigravity), and the `dmon` CLI. Full project: [ravindran-dev/Dmon](https://github.com/ravindran-dev/Dmon).
- **Productive Shell Architecture**: Optimized Zsh setup with autosuggestions, syntax highlighting, customized dircolors, and minimal git status prompt.
- **Modern CLI Stack**: Curated configuration for `bat`, `fzf`, `zoxide`, `fastfetch`, and AI-assisted terminal workflows.

---

## Repository Structure

```plaintext
dotfiles/
├── autosetup.sh          # Cross-distro automated installation script
├── chat.py               # Interactive CLI ChatGPT assistant with streaming
├── configs/
│   ├── sway/             # Dmon Sway/SwayFX config, session scripts, Waybar panel & popups
│   │   ├── config        # Main Sway config (keybindings, autostart, window rules)
│   │   ├── swayfx.conf   # SwayFX effects (blur, shadows, corners)
│   │   └── waybar/       # Waybar config, style, popups, icons, helper scripts
│   ├── dmon/themes/      # Dmon design-system themes (Void, Frost, AMOLED, Aurora, Carbon, Ember, Mono)
│   ├── ai-usage/         # Claude Code / Codex / Antigravity usage monitor
│   ├── pipewire/ wireplumber/  # Audio clock and ALSA headroom tweaks
│   ├── fastfetch/        # Fastfetch system info configurations (full & compact)
│   ├── kitty/            # GPU-accelerated Kitty terminal config
│   └── zsh/              # Base Zsh configuration files
├── hotspot/              # Original Rofi Wi-Fi Hotspot suite (Dmon now ships a native Rust hotspot panel)
│   ├── hotspot.py        # Core NetworkManager, firewall & SQLite backend
│   ├── hotspot.rasi      # Matte translucent Rofi popup theme
│   ├── install.py        # Auto-installer for Hyprland/Waybar integration
│   └── README.md         # Hotspot module documentation
├── openwhispr/           # OpenWhispr voice dictation integration (Sway keybinds live in configs/sway/config)
│   ├── hypr/             # D-Bus keybindings and window rules
│   ├── waybar/           # Waybar icon and suppression snippets
│   ├── open-whispr.env   # Environment variables configuration
│   ├── install.sh        # Automated setup script
│   └── README.md         # OpenWhispr module documentation
├── mirrorlist            # Curated, high-speed Arch Linux pacman mirrorlist
├── zsh/
│   └── .zshrc            # Production Zsh configuration with custom prompt & hooks
├── LICENSE               # MIT License
└── README.md             # Repository documentation
```

---

## Modules & Configuration

### 0. Dmon Desktop (`configs/sway/`, `configs/dmon/`)

The current desktop. Sway (SwayFX when installed) with one design system driving every surface.

- **Panel**: Waybar with a Dmon Command Hub (`Super`), launcher (`Super + D`), clipboard history (`Super + V`), media, network, Wi-Fi, Bluetooth, power, GPU and notification popups.
- **Themes**: `configs/dmon/themes/*.json` hold the seven palettes. `dmon theme set <name>` renders them to Sway, Waybar, GTK, kitty, mako and the lock screen.
- **Session**: idle lock, lid handling, resume fix, screenshots (`Print`, `Super + Shift + S`), volume and brightness OSDs, polkit agent, hybrid Intel/NVIDIA support.
- **Voice**: `Super + A` toggles Dmon Jarvis; `Super + \`` toggles OpenWhispr dictation.
- **Deploying**: paths in `configs/sway/config` use `/home/ravi`; the Dmon installer rewrites them to `$HOME`. If you copy these files by hand, replace `/home/ravi` with your own home directory. Install the full desktop with `./install-dmon.sh` from the [Dmon repo](https://github.com/ravindran-dev/Dmon).

### 1. Wi-Fi Hotspot Suite (`hotspot/`)

The original hotspot controller (Rofi UI, designed for Waybar and Hyprland desktops). On the Dmon desktop use the built-in hotspot popup (`Super + Shift + H`) instead:

- **Hardened Wireless Security**: Uses **WPA2-AES (CCMP)** with **PMF (802.11w)** and a fixed 2.4 GHz channel to prevent iOS *"Weak Security"* warnings and ensure instant discovery across Apple and Android devices.
- **Keyboard-Driven Menu (`Super + F`)**: Clean Rofi interface to start, stop, view credentials, and monitor connected devices.
- **Waybar Integration**: Live status icon with single-click toggle and menu actions.
- **Session & Device Auditing**: SQLite database logging client connections, live bandwidth usage, and firewall-level device blocking.
- **Security-First**: Passwords remain managed by NetworkManager and are never stored in version control.

### 2. OpenWhispr Voice Dictation Integration (`openwhispr/`)

Integration for [OpenWhispr](https://openwhispr.com) voice dictation (Hyprland rules in `openwhispr/`; the Sway keybinds are in `configs/sway/config`):

- **Hyprland Window Rules**: Strips borders, shadows, and blur from the floating circular mic pill without sacrificing clickability or responsive states.
- **Focus Preservation**: Prevents Hyprland (`follow_mouse = 1`) from stealing focus from active browser/editor windows.
- **Waybar Polish**: Formats the Control Panel with the official 3-bar waveform icon (`󰖁 `) and suppresses background recorder pills from cluttering workspaces.
- **Native D-Bus Keybinds**: Direct method calls via `com.openwhispr.App` for dictation (`SUPER + \``) and voice agent (`CTRL + SHIFT + SPACE`).

### 3. Zsh Shell Environment (`zsh/`)

Engineered for instant shell load times and fluid command execution:

- **Minimal Latency**: Pure Zsh configuration without sluggish framework overhead.
- **Dircolors Tuning**: Eliminates jarring background highlight boxes on world-writable directories.
- **Dynamic Git Status**: Real-time git branch indicator showing staged, modified, and untracked file states.
- **Smart Completion & History**: Case-insensitive autocompletions and substring history search using arrow keys.
- **Developer Aliases**: Standardized shortcuts for Git workflows, package management (`update`), and file viewing (`bat`).

### 4. Kitty Terminal & Fastfetch (`configs/`)

- **GPU Acceleration**: High-frame-rate rendering, smooth cursor trail, and truecolor support.
- **Visual Polish**: 90% background opacity, clean padding, and `FantasqueSansM Nerd Font Mono` typography.
- **Fastfetch Layouts**: Modular configurations offering both full hardware diagnostics and compact shell banners.

### 5. Automated System Setup (`autosetup.sh`)

An idempotent shell script that provisions a complete development workstation:

- **Multi-Distro Engine**: Autodetects **Arch Linux**, **Ubuntu**, and **Debian**.
- **Toolchain Installation**: Installs Rust/Cargo, base development toolchains, and AUR helpers (`paru`, `yay`).
- **Development Tooling**: Provisions `neovim`, `zsh`, `bat`, `fzf`, `zoxide`, `fastfetch`, and modern CLI utilities.
- **Desktop Environments**: Installs VS Code, Brave, Google Chrome, Spotify, and required Nerd Fonts.

### 6. Terminal ChatGPT Assistant (`chat.py`)

A lightweight Python CLI client for OpenAI models:

- Interactive, context-aware command line chat.
- Reads API key directly from the `OPENAI_KEY` environment variable.

---

## Installation & Setup

### 1. Clone the Repository

```bash
git clone https://github.com/ravindran-dev/dotfiles.git ~/dotfiles
cd ~/dotfiles
```

### 2. Run Full System Bootstrap (Fresh Install)

```bash
chmod +x autosetup.sh
./autosetup.sh
```

### 3. Standalone Hotspot Module Setup

```bash
cd ~/dotfiles/hotspot
sudo pacman -S --needed networkmanager dnsmasq rofi python libnotify
python3 install.py
hyprctl reload   # Hyprland only; on Sway: swaymsg reload
pkill -SIGUSR2 -x waybar
```

### 4. Deploy the Dmon Desktop Config

```bash
# Recommended: the full installer from the Dmon repo
git clone https://github.com/ravindran-dev/Dmon.git ~/dmon && ~/dmon/install-dmon.sh

# Or copy just the Sway config by hand (adjust /home/ravi first)
mkdir -p ~/.config/sway && cp -r ~/dotfiles/configs/sway/. ~/.config/sway/
sed -i "s|/home/ravi|$HOME|g" ~/.config/sway/config ~/.config/sway/swayfx.conf
swaymsg reload
```

### 5. Deploy Zsh Configuration

```bash
# Backup existing configuration
[ -f ~/.zshrc ] && mv ~/.zshrc ~/.zshrc.bak

# Deploy dotfiles configuration
cp ~/dotfiles/zsh/.zshrc ~/.zshrc
source ~/.zshrc
```

---

## Keybindings Reference

| Shortcut | Context | Action |
| :--- | :--- | :--- |
| `Super` / `Super + Space` | Sway | Dmon Command Hub |
| `Super + D` | Sway | App launcher |
| `Super + Return` | Sway | Terminal (kitty) |
| `Super + Q` | Sway | Close window |
| `Super + L` / `Super + Esc` | Sway | Lock screen |
| `Super + Shift + E` | Sway | Power menu |
| `Super + 1..5` | Sway | Switch workspace (`+ Shift` moves the window) |
| `Super + Tab` | Sway | Workspace overview |
| `Super + V` | Sway | Clipboard history |
| `Super + N` | Sway | Notification centre |
| `Super + W` | Sway | Wallpaper picker |
| `Super + A` | Sway | Toggle Dmon Jarvis |
| `Super + Shift + H` | Sway | Hotspot panel |
| `Super + \`` | Sway | Toggle OpenWhispr Voice Dictation |
| `Ctrl + Shift + Space` | Sway | Toggle OpenWhispr Voice Agent |
| `Print` / `Shift + Print` | Sway | Screenshot full / area |
| `Super + H` | Sway | Searchable keybinding list |
| `Alt + S` | Hotspot Password Dialog | Toggle Password Visibility |
| `Ctrl + R` | Zsh Terminal | Fuzzy Command History Search (`fzf`) |
| `Up / Down` | Zsh Terminal | History Prefix Search |


## License

This repository is licensed under the [MIT License](LICENSE).

<!-- about-the-author:start -->

<br />

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=6,11,20&height=120&section=header&text=About%20the%20Author&fontSize=30&fontColor=ffffff&fontAlignY=65&animation=fadeIn" width="100%" alt="About the Author" />

<a href="https://github.com/ravindran-dev">
  <img src="https://avatars.githubusercontent.com/ravindran-dev?size=220" width="110" alt="Ravindran S" />
</a>

<h3>Ravindran S</h3>

<a href="https://github.com/ravindran-dev">
  <img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=500&size=16&duration=2800&pause=900&color=7F3FF2&center=true&vCenter=true&width=520&height=32&lines=AI+%26+ML+Engineer;Linux+%26+Systems+Builder;Full-Stack+Developer;Edge+AI+%C2%B7+Wayland+%C2%B7+Rust" alt="AI & ML Engineer · Linux & Systems Builder · Full-Stack Developer" />
</a>

<p>
  <img src="https://img.shields.io/badge/B.E.%20CSE%20(AI%20%26%20ML)-Chennai%20Institute%20of%20Technology-7F3FF2?style=flat-square" alt="B.E. CSE (AI & ML), Chennai Institute of Technology" />
  <img src="https://img.shields.io/badge/Based%20in-Chennai%2C%20India-1f2937?style=flat-square" alt="Chennai, India" />
</p>

<sub>I build keyboard-first Linux desktops, small and fast edge-AI models, and full-stack products that run where people need them.</sub>

<br /><br />

<table>
  <tr>
    <td align="center" width="25%"><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Animals/Penguin.png" width="36" alt="" /><br /><b>Linux &amp; Systems</b><br /><sub>Wayland desktops, Arch tooling, kernel-level security</sub></td>
    <td align="center" width="25%"><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Hand%20gestures/Brain.png" width="36" alt="" /><br /><b>Edge AI &amp; ML</b><br /><sub>Sub-1 GFLOP vision models, local LLM agents</sub></td>
    <td align="center" width="25%"><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Objects/Laptop.png" width="36" alt="" /><br /><b>Full-Stack</b><br /><sub>FastAPI, TypeScript and Next.js, native Kotlin</sub></td>
    <td align="center" width="25%"><img src="https://raw.githubusercontent.com/Tarikul-Islam-Anik/Animated-Fluent-Emojis/master/Emojis/Objects/Keyboard.png" width="36" alt="" /><br /><b>R NVIM</b><br /><sub>A fast, keyboard-first Neovim setup</sub></td>
  </tr>
</table>

<br />

<img src="https://skillicons.dev/icons?i=py,cpp,rust,go,ts,react,fastapi,pytorch,linux,arch,docker,aws&theme=dark" alt="Python, C++, Rust, Go, TypeScript, React, FastAPI, PyTorch, Linux, Arch, Docker, AWS" />

<br /><br />

<a href="https://ravindran-dev.github.io"><img src="https://img.shields.io/badge/Portfolio-ravindran--dev.github.io-7F3FF2?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Portfolio" /></a>
<a href="https://github.com/ravindran-dev"><img src="https://img.shields.io/badge/GitHub-ravindran--dev-181717?style=for-the-badge&logo=github&logoColor=white" alt="GitHub" /></a>
<a href="https://www.linkedin.com/in/ravindran-s-982702327"><img src="https://img.shields.io/badge/LinkedIn-Ravindran%20S-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn" /></a>
<br />
<a href="https://leetcode.com/u/ravindrans_dev/"><img src="https://img.shields.io/badge/LeetCode-ravindrans__dev-FFA116?style=for-the-badge&logo=leetcode&logoColor=111111" alt="LeetCode" /></a>
<a href="https://stackoverflow.com/users/32134462/ravindran-s"><img src="https://img.shields.io/badge/Stack%20Overflow-Ravindran%20S-F58025?style=for-the-badge&logo=stackoverflow&logoColor=white" alt="Stack Overflow" /></a>
<a href="mailto:ravindrans.dev@gmail.com"><img src="https://img.shields.io/badge/Email-ravindrans.dev%40gmail.com-EA4335?style=for-the-badge&logo=gmail&logoColor=white" alt="Email" /></a>

<br /><br />

<a href="https://github.com/ravindran-dev"><img src="https://img.shields.io/github/followers/ravindran-dev?label=Follow%20%40ravindran-dev&style=social" alt="Follow @ravindran-dev" /></a>

<sub>If this project helped you, a star on the repo means a lot.</sub>

<img src="https://capsule-render.vercel.app/api?type=waving&color=gradient&customColorList=6,11,20&height=90&section=footer" width="100%" alt="" />

</div>

<!-- about-the-author:end -->
