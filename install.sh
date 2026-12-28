#!/bin/bash
# Installs Plak on a Mac with Apple Silicon. Safe to run again: it picks up where it left off.
#   ./install.sh                 app and `plak` command
#   ./install.sh --instruments   also the sampled instruments (about 2.4 GB on disk, 8 GB to download)
set -euo pipefail
cd "$(dirname "$0")"
here="$PWD"
# Whatever serves only to install goes here, and goes away at the end: downloads, build tools, caches.
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
say() { printf '\n\033[1m%s\033[0m\n' "$1"; }

[ "$(uname -sm)" = "Darwin arm64" ] || { echo "Plak needs a Mac with Apple Silicon (M1 or later)." >&2; exit 1; }
command -v brew >/dev/null || { echo "Plak needs Homebrew: https://brew.sh" >&2; exit 1; }

say "Base programs"
need() { command -v "$1" >/dev/null || missing+=("$2"); }
missing=()
need ffmpeg ffmpeg; need rubberband rubberband; need fluidsynth fluid-synth; need deno deno
need uv uv
if [ ${#missing[@]} -gt 0 ]; then HOMEBREW_CACHE="$work/brew" brew install "${missing[@]}"; else echo "already there"; fi

say "Server"
(cd server && UV_CACHE_DIR="$work/uv" uv sync --no-dev)
# macOS keeps the packages compressed: half the space, the same bytes for whoever reads them.
server/.venv/bin/python -c 'import sys, pathlib; from plak.core import fetching as f; p = pathlib.Path(sys.argv[1]); f.compact_anywhere(p)' "$here/server/.venv"

say "Audio engine"
engine/build.sh native

say "Interface"
# Built beside, and only with what deno.lock says, byte for byte: here just the result arrives.
mkdir "$work/web"
tar -C web --exclude ./node_modules --exclude ./dist -cf - . | tar -C "$work/web" -xf -
(cd "$work/web" && export DENO_DIR="$work/deno" && deno install --quiet --frozen && deno task build)
rm -rf web/dist && mv "$work/web/dist" web/dist

say "plak command"
mkdir -p "$HOME/.local/bin"
ln -sfn "$here/scripts/plak" "$HOME/.local/bin/plak"
echo "$HOME/.local/bin/plak"

if [ "${1:-}" = --instruments ]; then
  say "Instruments (about 2.4 GB on disk, 8 GB to download)"
  server/.venv/bin/python scripts/install-instruments.py
fi

say "Ready"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) echo "Open it with: plak" ;;
  *) echo "Open it with: ~/.local/bin/plak" ;;
esac
command -v claude >/dev/null || echo "The chat needs Claude Code: https://claude.com/claude-code"
