#!/usr/bin/env bash
# Build the Linux adbBridge binary with PyInstaller.
#
# Produces dist/adbBridge (one file, no Python needed on the target machine)
# plus app.png for the desktop entry.
#
# Requires: python3-venv, python3-tk, and a network for the first run
# (creates .venv and installs requirements.txt + pyinstaller).

set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
    echo "Creating venv (.venv)…"
    python3 -m venv --system-site-packages .venv   # keep system Tk + Tcl
fi
# `-m pip`, not `.venv/bin/pip`: the console scripts carry an absolute shebang,
# so they break the moment the folder is moved or copied. The python binary and
# site-packages are relative, so going through them keeps working.
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt pyinstaller

echo "Generating app.png…"
.venv/bin/python adbbridge.py --make-icon app.png

echo "Building (this takes a minute or two)…"
.venv/bin/python -m PyInstaller --noconfirm --clean adbbridge-linux.spec

if [ ! -x dist/adbBridge ]; then
    echo "ERROR: build finished but dist/adbBridge is missing." >&2
    exit 1
fi

echo
echo "Done: dist/adbBridge"
echo "Install into the desktop menu (user level, no sudo):"
echo "    cp dist/adbBridge ~/.local/bin/ && cp app.png ~/.local/share/icons/hicolor/256x256/apps/adbBridge.png && cp adbBridge.desktop ~/.local/share/applications/"
