#!/usr/bin/env bash
# OmniPointer installer for macOS: creates ~/.omnipointer/venv and an `omnipointer` command.
set -euo pipefail
# Where the downloads are: next to this script on the NAS, or the GitHub release for the public site.
FILES="__FILES_URL__"
if [ -n "${OMP_BASE:-}" ]; then FILES="$OMP_BASE/downloads"; fi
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
curl -fsSL "$FILES/$WHEEL" -o "$TMP/$WHEEL"
"$HOME_DIR/venv/bin/python" -m pip install --quiet "$TMP/$WHEEL"
# pip skips a wheel whose version is already installed, so replace it to pick up a rebuilt one.
"$HOME_DIR/venv/bin/python" -m pip install --quiet --force-reinstall --no-deps "$TMP/$WHEEL"
rm -rf "$TMP"

BIN="/usr/local/bin"
if [ ! -w "$BIN" ]; then BIN="$HOME/.local/bin"; mkdir -p "$BIN"; fi
ln -sf "$HOME_DIR/venv/bin/omnipointer" "$BIN/omnipointer"

# macOS doesn't put ~/.local/bin on the PATH, so add it to the login shell's profile.
PATH_NOTE=""
case ":$PATH:" in
  *":$BIN:"*) ;;
  *)
    PROFILE=""
    LOGIN_SHELL="${SHELL:-}"
    if [ "$BIN" = "$HOME/.local/bin" ]; then
      case "${LOGIN_SHELL##*/}" in
        zsh) PROFILE="${ZDOTDIR:-$HOME}/.zprofile" ;;
        bash)
          PROFILE="$HOME/.bash_profile"
          for f in "$HOME/.bash_profile" "$HOME/.bash_login" "$HOME/.profile"; do
            if [ -f "$f" ]; then PROFILE="$f"; break; fi
          done ;;
      esac
    fi
    if [ -n "$PROFILE" ] && { grep -qs '\.local/bin' "$PROFILE" ||
        printf '\n# Added by the OmniPointer installer\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$PROFILE"; }; then
      PATH_NOTE="   Open a new Terminal window to use the omnipointer command ($PROFILE puts $BIN on your PATH)."
    else
      PATH_NOTE="   Note: add $BIN to your PATH, or run $HOME_DIR/venv/bin/omnipointer"
    fi ;;
esac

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
if [ -n "$PATH_NOTE" ]; then echo "$PATH_NOTE"; fi
echo
echo "Checking the macOS permissions OmniPointer needs to move the pointer and read the keyboard ..."
# Asking macOS is what adds Terminal to the Accessibility and Input Monitoring lists in System Settings.
if ! "$HOME_DIR/venv/bin/omnipointer" permissions </dev/null; then
  open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility" 2>/dev/null || true
fi
