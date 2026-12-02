#!/bin/sh
# Install Gary, then start its setup.
#
#   curl -fsSL https://raw.githubusercontent.com/TheSolyboy/gary/main/install.sh | sh
#
# What it does: installs uv (Astral's Python tool manager) if it isn't there, installs Gary as a
# uv tool (its own Python 3.12 and environment, nothing system-wide), puts `gary` on your PATH,
# and runs `gary setup`. To update later: `gary update`.
#
# Options (environment variables):
#   GARY_SOURCE=...   install from this instead of GitHub (a checkout, a .tar.gz or a git URL)
#   GARY_NO_SETUP=1   install only, don't start the setup
set -eu

REPO="TheSolyboy/gary"
ORIGINAL_PATH="$PATH"
SOURCE="${GARY_SOURCE:-https://github.com/$REPO/archive/refs/heads/main.tar.gz}"

say() { printf '%s\n' "$*"; }
orange() { if [ -t 1 ]; then printf '\033[38;2;242;144;43m%s\033[0m\n' "$*"; else say "$*"; fi; }
fail() { printf 'gary install: %s\n' "$*" >&2; exit 1; }

case "$(uname -s)" in
  Linux|Darwin) ;;
  *) fail "Gary runs on Linux and macOS (on Windows, use WSL)." ;;
esac

orange "Installing Gary"

# uv ------------------------------------------------------------------------------------------
if ! command -v uv >/dev/null 2>&1; then
  for dir in "$HOME/.local/bin" "$HOME/.cargo/bin"; do
    [ -x "$dir/uv" ] && PATH="$dir:$PATH" && export PATH
  done
fi
if ! command -v uv >/dev/null 2>&1; then
  say "Installing uv (https://docs.astral.sh/uv/) ..."
  if command -v curl >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
  elif command -v wget >/dev/null 2>&1; then
    wget -qO- https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
  else
    fail "needs curl or wget to download uv."
  fi
  PATH="$HOME/.local/bin:$PATH"
  export PATH
  command -v uv >/dev/null 2>&1 || fail "uv was installed but can't be found. Open a new terminal and run this again."
fi

# Gary ----------------------------------------------------------------------------------------
say "Installing Gary from $SOURCE ..."
# the newest commit's own archive: a fresh address, so uv never reuses an older build, and
# gary update knows what is installed (gary-install.json)
SHA=""
if [ -z "${GARY_SOURCE:-}" ]; then
  if command -v curl >/dev/null 2>&1; then
    API=$(curl -fsSL "https://api.github.com/repos/$REPO/commits/main" 2>/dev/null || true)
  else
    API=$(wget -qO- "https://api.github.com/repos/$REPO/commits/main" 2>/dev/null || true)
  fi
  SHA=$(printf '%s' "$API" | grep -m1 '"sha"' | sed 's/.*"sha": *"\([0-9a-f]*\)".*/\1/')
  [ -n "$SHA" ] && SOURCE="https://github.com/$REPO/archive/$SHA.tar.gz"
fi
uv tool install --quiet --force --reinstall-package gary-agent --python 3.12 "$SOURCE" || fail "installing Gary failed (see above)."

BIN="$(uv tool dir --bin 2>/dev/null || printf '%s' "$HOME/.local/bin")"
PATH="$BIN:$PATH"
export PATH
[ -n "$SHA" ] && gary update --stamp "$SHA" >/dev/null 2>&1 || true
case ":$ORIGINAL_PATH:" in
  *":$BIN:"*) ;;
  *)
    uv tool update-shell >/dev/null 2>&1 || true
    say "Added $BIN to your PATH. Open a new terminal (or run: export PATH=\"$BIN:\$PATH\") to use gary there."
    ;;
esac

command -v gary >/dev/null 2>&1 || fail "gary was installed but can't be found in $BIN."
orange "Gary $(gary --version 2>/dev/null | awk '{print $NF}') is installed."

# setup ---------------------------------------------------------------------------------------
if [ "${GARY_NO_SETUP:-}" = "1" ]; then
  say "Run 'gary setup' when you're ready."
  exit 0
fi
# Piped from curl, this script's input is the script itself: the setup asks on the terminal.
if [ -r /dev/tty ] && (: </dev/tty) 2>/dev/null; then
  exec gary setup </dev/tty
fi
say "No terminal to ask questions on. Run 'gary setup' to finish."
