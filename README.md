# Arch Linux Dotfiles & Workstation Environment

A minimalist, high-performance workstation configuration featuring Hyprland, Waybar, Zsh, Kitty, and automated provisioning.

[![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=for-the-badge&logo=arch-linux&logoColor=white)](https://archlinux.org)
[![Hyprland](https://img.shields.io/badge/Hyprland-00AAEE?style=for-the-badge&logo=wayland&logoColor=white)](https://hyprland.org)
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
- **GRAPHITE SwayFX Companion (`~/swayfx`)**: Monochrome SwayFX desktop consuming `hotspot/` and `openwhispr/` from this repo, with logo-only Waybar AI usage monitors (Claude Code, Codex, Antigravity) with per-provider quota popups, `Super + v` text + image clipboard history (`cliphist` + `wofi`), and a centered Active Window + `mako` Notification Center popup (per-item clear, Clear All, and Do Not Disturb).
- **Productive Shell Architecture**: Optimized Zsh setup with autosuggestions, syntax highlighting, customized dircolors, and minimal git status prompt.
- **Modern CLI Stack**: Curated configuration for `bat`, `fzf`, `zoxide`, `fastfetch`, and AI-assisted terminal workflows.

---

## Repository Structure

```plaintext
dotfiles/
├── autosetup.sh          # Cross-distro automated installation script
├── chat.py               # Interactive CLI ChatGPT assistant with streaming
├── configs/
│   ├── fastfetch/        # Fastfetch system info configurations (full & compact)
│   ├── kitty/            # GPU-accelerated Kitty terminal config & color themes
│   └── zsh/              # Base Zsh configuration files
├── hotspot/              # Complete Wi-Fi Hotspot management suite
│   ├── hotspot.py        # Core NetworkManager, firewall & SQLite backend
│   ├── hotspot.rasi      # Matte translucent Rofi popup theme
│   ├── install.py        # Auto-installer for Hyprland/Waybar integration
│   └── README.md         # Hotspot module documentation
├── openwhispr/           # OpenWhispr voice dictation Hyprland & Waybar integration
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

### 1. Wi-Fi Hotspot Suite (`hotspot/`)

An interactive hotspot controller designed for Waybar and Hyprland desktops:

- **Hardened Wireless Security**: Uses **WPA2-AES (CCMP)** with **PMF (802.11w)** and a fixed 2.4 GHz channel to prevent iOS *"Weak Security"* warnings and ensure instant discovery across Apple and Android devices.
- **Keyboard-Driven Menu (`Super + F`)**: Clean Rofi interface to start, stop, view credentials, and monitor connected devices.
- **Waybar Integration**: Live status icon with single-click toggle and menu actions.
- **Session & Device Auditing**: SQLite database logging client connections, live bandwidth usage, and firewall-level device blocking.
- **Security-First**: Passwords remain managed by NetworkManager and are never stored in version control.

### 2. OpenWhispr Voice Dictation Integration (`openwhispr/`)

Seamless integration for [OpenWhispr](https://openwhispr.com) voice dictation on Hyprland:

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
hyprctl reload
pkill -SIGUSR2 -x waybar
```

### 4. Deploy Zsh Configuration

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
| `Super + F` | Hyprland | Open Hotspot Settings Menu / Close Dialog |
| `Super + \`` | Hyprland | Toggle OpenWhispr Voice Dictation |
| `Ctrl + Shift + Space` | Hyprland | Toggle OpenWhispr Voice Agent |
| `Right Click` | Waybar Hotspot | Toggle Hotspot ON / OFF |
| `Left Click` | Waybar Hotspot | Open Hotspot GUI Menu |
| `Alt + S` | Hotspot Password Dialog | Toggle Password Visibility |
| `Ctrl + R` | Zsh Terminal | Fuzzy Command History Search (`fzf`) |
| `Up / Down` | Zsh Terminal | History Prefix Search |

---

## Author & Connect

<div align="center">

<a href="https://github.com/ravindran-dev">
  <img src="https://github.com/ravindran-dev.png?size=160" width="92" height="92" alt="Ravindran S" />
</a>

### Ravindran S

<strong>Software Development Engineer</strong> · <strong>Systems, Edge AI &amp; Linux Craft</strong><br />
<sub>Engineering sub-1 GFLOP Edge AI models, low-level Linux systems, and keyboard-first Wayland environments.</sub>

<br /><br />

<a href="https://ravindran-dev.github.io">
  <img src="https://img.shields.io/badge/Portfolio-ravindran--dev.github.io-B8F53D?style=for-the-badge&logo=vercel&logoColor=090B0E" alt="Portfolio" />
</a>
<a href="https://github.com/ravindran-dev">
  <img src="https://img.shields.io/badge/GitHub-@ravindran--dev-181D24?style=for-the-badge&logo=github&logoColor=F4F6F8" alt="GitHub" />
</a>
<a href="https://www.linkedin.com/in/ravindran-s-982702327">
  <img src="https://img.shields.io/badge/LinkedIn-Ravindran%20S-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white" alt="LinkedIn" />
</a>
<a href="https://leetcode.com/u/ravindrans_dev/">
  <img src="https://img.shields.io/badge/LeetCode-ravindrans__dev-FFA116?style=for-the-badge&logo=leetcode&logoColor=090B0E" alt="LeetCode" />
</a>
<a href="mailto:ravindrans.dev@gmail.com">
  <img src="https://img.shields.io/badge/Email-ravindrans.dev@gmail.com-EA4335?style=for-the-badge&logo=gmail&logoColor=white" alt="Email" />
</a>

<br /><br />

| Domain | Focus |
| :---: | :--- |
| **Linux &amp; Systems** | Wayland compositors, desktop tooling, Arch provisioning &amp; kernel-level security |
| **Edge AI &amp; ML** | Sub-1 GFLOP vision models, local LLM agents &amp; offline inference runtimes |
| **Full-Stack** | FastAPI, TypeScript / Next.js, native Kotlin &amp; hackathon-grade product builds |
| **Neovim (`R NVIM`)** | Minimal, fast, keyboard-first personal Neovim distribution |

</div>

---

## License

This repository is licensed under the [MIT License](LICENSE).
