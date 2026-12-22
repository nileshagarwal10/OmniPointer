#!/usr/bin/env bash
# OmniPointer installer for Linux (X11): creates ~/.omnipointer/venv and an `omnipointer` command.
set -euo pipefail
BASE="${OMP_BASE:-__BASE_URL__}"
WHEEL="__WHEEL__"
HOME_DIR="$HOME/.omnipointer"

command -v python3 >/dev/null 2>&1 || { echo "Python 3.10+ is required (e.g. sudo apt install python3 python3-venv python3-tk)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "Python 3.10+ is required."; exit 1; }
python3 -c 'import venv' 2>/dev/null || { echo "Install venv support first: sudo apt install python3-venv"; exit 1; }

echo "Installing OmniPointer into $HOME_DIR/venv ..."
mkdir -p "$HOME_DIR"
python3 -m venv "$HOME_DIR/venv"
"$HOME_DIR/venv/bin/python" -m pip install --quiet --upgrade pip
TMP="$(mktemp -d)"
curl -fsSL "$BASE/downloads/$WHEEL" -o "$TMP/$WHEEL"
"$HOME_DIR/venv/bin/python" -m pip install --quiet "$TMP/$WHEEL"
# pip skips a wheel whose version is already installed, so replace it to pick up a rebuilt one.
"$HOME_DIR/venv/bin/python" -m pip install --quiet --force-reinstall --no-deps "$TMP/$WHEEL"
rm -rf "$TMP"

BIN="$HOME/.local/bin"
mkdir -p "$BIN"
ln -sf "$HOME_DIR/venv/bin/omnipointer" "$BIN/omnipointer"

echo
echo "✅ OmniPointer installed. Run:  omnipointer join <GROUP-ID>"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "   Note: add $BIN to your PATH.";; esac
echo "   Linux devices receive the shared mouse & keyboard (X11 session required)."
