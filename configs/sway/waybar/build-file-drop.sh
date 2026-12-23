#!/usr/bin/env bash
set -euo pipefail
source_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
gtk_flags="$(pkg-config --cflags --libs gtk+-3.0 wayland-client json-c)"
read -r -a flags <<< "$gtk_flags"
mkdir -p "$(dirname "$1")"
"${CC:-cc}" -O2 -fPIC -shared -Wall -Wextra -Wno-unused-parameter -Wl,-z,defs \
    "$source_dir/file-drop.c" -o "$1" "${flags[@]}"
