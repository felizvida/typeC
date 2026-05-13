#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

TAG="${1:-${GITHUB_REF_NAME:-local}}"
PYTHON_BIN="${PYTHON:-python3}"
APP_NAME="typeC"
BUNDLE_ID="${TYPEC_BUNDLE_ID:-com.felizvida.typec}"
DMG_TIMEOUT_SECONDS="${TYPEC_DMG_TIMEOUT_SECONDS:-180}"
BUILD_DIR="$ROOT_DIR/build/pyinstaller"
DIST_DIR="$ROOT_DIR/dist"
ARTIFACT_DIR="$ROOT_DIR/artifacts"
APP_PATH="$DIST_DIR/$APP_NAME.app"

export PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-$BUILD_DIR/config}"

rm -rf "$BUILD_DIR" "$APP_PATH" "$DIST_DIR/$APP_NAME" "$ARTIFACT_DIR"
mkdir -p "$ARTIFACT_DIR"

"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --onedir \
  --windowed \
  --name "$APP_NAME" \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --distpath "$DIST_DIR" \
  --workpath "$BUILD_DIR" \
  --specpath "$BUILD_DIR" \
  usb_cable_inspector_gui.py

/usr/bin/ditto -c -k --keepParent "$APP_PATH" "$ARTIFACT_DIR/typeC-$TAG-macOS-app.zip"

if [[ "${TYPEC_BUILD_DMG:-1}" != "0" ]] && command -v hdiutil >/dev/null 2>&1; then
  "$PYTHON_BIN" - "$DMG_TIMEOUT_SECONDS" \
    /usr/bin/hdiutil create \
    -volname "typeC $TAG" \
    -srcfolder "$APP_PATH" \
    -ov \
    -format UDZO \
    "$ARTIFACT_DIR/typeC-$TAG-macOS.dmg" <<'PY'
import subprocess
import sys

timeout = int(sys.argv[1])
command = sys.argv[2:]
try:
    subprocess.run(command, check=True, timeout=timeout)
except subprocess.TimeoutExpired:
    print(f"hdiutil timed out after {timeout} seconds", file=sys.stderr)
    raise SystemExit(124)
PY
fi

(
  cd "$ARTIFACT_DIR"
  shasum -a 256 * > "typeC-$TAG-macOS.sha256"
)
