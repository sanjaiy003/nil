#!/usr/bin/env bash
# Build Nil for macOS (Nil.app, zipped, plus a .dmg) or Linux (a single Nil program file).
# Windows uses build.bat. Run from this folder:   ./build.sh
#
#   macOS needs:  Python 3.11+ (python.org or Homebrew)
#   Linux needs:  python3, python3-venv, python3-gi, gir1.2-webkit2-4.1 (Debian/Ubuntu names)
set -euo pipefail
cd "$(dirname "$0")"
OS="$(uname -s)"
PY="${PYTHON:-python3}"

if [ "$OS" = "Linux" ]; then
  # GTK/WebKit come from the system, so the build environment must see the system's packages
  "$PY" -m venv --system-site-packages .venv-build
else
  "$PY" -m venv .venv-build
fi
. .venv-build/bin/activate
pip install -q -r requirements.txt pyinstaller pytest
[ "$OS" = "Darwin" ] && pip install -q pyobjc-core pyobjc-framework-Cocoa pyobjc-framework-WebKit

echo "Running tests..."
python -m pytest -q tests

echo "Getting Nil's helper tools for this system..."
python -m nil.tools tools || true

COMMON=(--noconfirm --clean --name Nil --add-data "ui:ui" --add-data "tools:tools" --add-data "assets:assets"
        --hidden-import nil.macdisk --hidden-import nil.linux_disk)
if [ "$OS" = "Darwin" ]; then
  pyinstaller "${COMMON[@]}" --windowed --icon assets/nil.icns --osx-bundle-identifier app.nil.erase main.py
  # Nil needs administrator rights for disks; it asks with the system's own password dialog when started.
  ditto -c -k --keepParent dist/Nil.app dist/Nil-mac.zip
  rm -f dist/Nil.dmg
  hdiutil create -volname Nil -srcfolder dist/Nil.app -ov -format UDZO dist/Nil.dmg >/dev/null
  echo "Built dist/Nil.app, dist/Nil-mac.zip (for updates) and dist/Nil.dmg (for people to download)."
else
  pyinstaller "${COMMON[@]}" --onefile --windowed main.py
  mv -f dist/Nil dist/Nil-linux-x86_64
  chmod +x dist/Nil-linux-x86_64
  echo "Built dist/Nil-linux-x86_64. Start it, and it asks for the administrator password."
fi
