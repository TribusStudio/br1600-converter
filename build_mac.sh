#!/bin/zsh
# Build "dist/BR1600 to Logic.app" for Apple Silicon (arm64) with PyInstaller.
# Usage: ./build_mac.sh            (uses Homebrew python3.14 by default)
#        PYTHON=/path/to/python3 ./build_mac.sh
# The version comes from br1600/__init__.py (__version__).
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="BR1600 to Logic"
PYTHON="${PYTHON:-/opt/homebrew/bin/python3.14}"
VENV=.venv-build
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' br1600/__init__.py)
ZIP="dist/BR1600-to-Logic-$VERSION-macOS-arm64.zip"

[[ "$(uname -m)" == arm64 ]] || { echo "Build on an Apple Silicon Mac"; exit 1; }
"$PYTHON" -c "import tkinter" || { echo "$PYTHON has no Tkinter (brew install python-tk@3.14)"; exit 1; }

[[ -x $VENV/bin/python ]] || "$PYTHON" -m venv $VENV
$VENV/bin/python -m pip install --quiet --upgrade pip "pyinstaller>=6.10" "tkinterdnd2>=0.4"

$VENV/bin/python -m unittest discover -s tests

rm -rf build "dist/$APP_NAME.app" dist/*.zip(N)
$VENV/bin/python -m PyInstaller \
  --noconfirm --clean --windowed \
  --name "$APP_NAME" \
  --target-arch arm64 \
  --collect-all tkinterdnd2 \
  --osx-bundle-identifier studio.tribus.br1600tologic \
  --distpath dist --workpath build --specpath build \
  br1600_to_logic.py

# Stamp the version into the bundle, then re-apply the ad-hoc signature the plist edit invalidated.
PLIST="dist/$APP_NAME.app/Contents/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
codesign --force --deep --sign - "dist/$APP_NAME.app"

# Zip for sharing (ditto keeps the bundle's symlinks and signature intact).
ditto -c -k --keepParent "dist/$APP_NAME.app" "$ZIP"
rm -rf build
echo "Built: dist/$APP_NAME.app ($VERSION) and $ZIP"
