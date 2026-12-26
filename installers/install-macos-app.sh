#!/usr/bin/env bash
# OmniPointer for Macs with Apple silicon: installs or updates OmniPointer.app in Applications, then opens it.
#   curl -fsSL __BASE_URL__/downloads/install-macos-app.sh | bash
# macOS warns "Apple could not verify OmniPointer is free of malware" only about apps downloaded in a browser
# (OmniPointer isn't notarized by Apple). Downloaded here, with curl, the app opens without that warning. The
# download is checked against the website's SHA-256 checksum first.
set -euo pipefail
# The website's address (for manifest.json), and where the downloads are: next to this script on the NAS, or the
# GitHub release for the public site.
BASE="__BASE_URL__"
FILES="__FILES_URL__"
if [ -n "${OMP_BASE:-}" ]; then BASE="$OMP_BASE"; FILES="$OMP_BASE/downloads"; fi
DMG="OmniPointer-macOS.dmg"
APP_BIN="OmniPointer.app/Contents/MacOS/OmniPointer"

if [ "$(uname -m)" != "arm64" ]; then
  echo "This Mac has an Intel processor, and the OmniPointer app is for Apple silicon. Install the command-line"
  echo "version instead:  curl -fsSL $BASE/downloads/install-macos.sh | bash"
  exit 1
fi

TMP="$(mktemp -d)"
MNT="$TMP/mnt"
cleanup() {
  hdiutil detach -quiet "$MNT" >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap cleanup EXIT

echo "Downloading OmniPointer..."
curl -fsSL "$FILES/$DMG" -o "$TMP/$DMG"
manifest="$(curl -fsSL "$BASE/downloads/manifest.json" 2>/dev/null || true)"
want=""
if [ -n "$manifest" ]; then
  want="$(osascript -l JavaScript -e 'function run(argv) {
    const f = (JSON.parse(argv[0]).files || []).find((f) => f.name === argv[1]);
    return (f && f.sha256) || "";
  }' "$manifest" "$DMG" 2>/dev/null | tr 'A-F' 'a-f' || true)"
fi
got="$(shasum -a 256 "$TMP/$DMG" | cut -d' ' -f1)"
if [ -n "$want" ] && [ "$want" != "$got" ]; then
  echo "The download is incomplete or damaged, so nothing was changed. Please run the command again."
  exit 1
fi

# Close a running OmniPointer, as its Quit button would, so that the new one can take its place.
if printf 'quit\n' | nc -G 2 -w 3 127.0.0.1 47813 >/dev/null 2>&1; then
  echo "Closing the running OmniPointer to update it..."
  for _ in $(seq 40); do
    nc -z -G 1 127.0.0.1 47813 >/dev/null 2>&1 || break
    sleep 0.25
  done
fi
# Anything left is stuck, such as an earlier launch that macOS held back while it asked about the app.
if pgrep -f "$APP_BIN" >/dev/null 2>&1; then
  pkill -f "$APP_BIN" 2>/dev/null || true
  sleep 1
  pkill -9 -f "$APP_BIN" 2>/dev/null || true
fi

err="$TMP/hdiutil.txt"
if ! hdiutil attach -nobrowse -readonly -quiet -mountpoint "$MNT" "$TMP/$DMG" 2>"$err"; then
  cat "$err" >&2
  exit 1
fi
DEST="/Applications"
if [ ! -w "$DEST" ]; then DEST="$HOME/Applications"; mkdir -p "$DEST"; fi
if ! rm -rf "$DEST/OmniPointer.app" 2>/dev/null; then
  echo "Couldn't replace $DEST/OmniPointer.app. Move it to the Trash, then run this command again."
  exit 1
fi
ditto "$MNT/OmniPointer.app" "$DEST/OmniPointer.app"
hdiutil detach -quiet "$MNT" >/dev/null 2>&1 || true
xattr -dr com.apple.quarantine "$DEST/OmniPointer.app" 2>/dev/null || true

echo
echo "✅ OmniPointer is installed in $DEST. Opening it..."
open "$DEST/OmniPointer.app"
echo "   When macOS asks, allow OmniPointer to find devices on your local network. Then turn on OmniPointer in"
echo "   Accessibility and Input Monitoring: the app shows what's still missing, with buttons that open each list."
