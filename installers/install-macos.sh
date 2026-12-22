#!/usr/bin/env bash
# OmniPointer installer for macOS: creates ~/.omnipointer/venv and an `omnipointer` command.
set -euo pipefail
BASE="${OMP_BASE:-__BASE_URL__}"
WHEEL="__WHEEL__"
HOME_DIR="$HOME/.omnipointer"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is required. Install it with:  xcode-select --install   (or from https://www.python.org/downloads/)"
  exit 1
fi
python3 - <<'EOF' || { echo "Python 3.10+ is required (found $(python3 --version))."; exit 1; }
import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)
EOF

echo "Installing OmniPointer into $HOME_DIR/venv ..."
mkdir -p "$HOME_DIR"
python3 -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/python" -m pip install --quiet --upgrade pip
TMP="$(mktemp -d)"
curl -fsSL "$BASE/downloads/$WHEEL" -o "$TMP/$WHEEL"
"$HOME_DIR/venv/bin/python" -m pip install --quiet "$TMP/$WHEEL"
rm -rf "$TMP"

BIN="/usr/local/bin"
if [ ! -w "$BIN" ]; then BIN="$HOME/.local/bin"; mkdir -p "$BIN"; fi
ln -sf "$HOME_DIR/venv/bin/omnipointer" "$BIN/omnipointer"

mkdir -p "$HOME/Applications"
cat > "$HOME/Applications/OmniPointer.command" <<EOF
#!/bin/bash
exec "$HOME_DIR/venv/bin/omnipointer"
EOF
chmod +x "$HOME/Applications/OmniPointer.command"

echo
echo "✅ OmniPointer installed."
echo "   Run:  omnipointer            (menu)   |  omnipointer join <GROUP-ID>  |  omnipointer host"
echo "   Or double-click ~/Applications/OmniPointer.command"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "   Note: add $BIN to your PATH (echo 'export PATH=\"$BIN:\$PATH\"' >> ~/.zshrc)";; esac
echo
echo "⚠️  Grant permissions so OmniPointer can move the pointer and read the keyboard:"
echo "   System Settings → Privacy & Security → Accessibility AND Input Monitoring → enable Terminal"
echo "   (then quit and reopen Terminal)."
open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility" 2>/dev/null || true
