#!/bin/bash
# Installs Plak on a Mac with Apple Silicon. Safe to run again: it picks up where it left off.
#   ./install.sh                 app and `plak` command
#   ./install.sh --instruments   also the sampled instruments (about 2.4 GB on disk, 8 GB to download)
set -euo pipefail
cd "$(dirname "$0")"
here="$PWD"
say() { printf '\n\033[1m%s\033[0m\n' "$1"; }

[ "$(uname -sm)" = "Darwin arm64" ] || { echo "Plak needs a Mac with Apple Silicon (M1 or later)." >&2; exit 1; }
command -v brew >/dev/null || { echo "Plak needs Homebrew: https://brew.sh" >&2; exit 1; }

say "Base programs"
need() { command -v "$1" >/dev/null || missing+=("$2"); }
missing=()
need ffmpeg ffmpeg; need rubberband rubberband; need fluidsynth fluid-synth; need deno deno
need uv uv; need node node; need cargo rust
if [ ${#missing[@]} -gt 0 ]; then brew install "${missing[@]}"; else echo "already there"; fi

say "Server"
(cd server && uv sync --no-dev)

say "Audio engine"
engine/build.sh native

say "Interface"
(cd web && npm ci --no-fund --no-audit && npm run build)

say "plak command"
mkdir -p "$HOME/.local/bin"
ln -sfn "$here/scripts/plak" "$HOME/.local/bin/plak"
echo "$HOME/.local/bin/plak"

if [ "${1:-}" = --instruments ]; then
  say "Instruments (about 2.4 GB on disk, 8 GB to download)"
  (cd server && uv run --no-dev python ../scripts/install-instruments.py)
fi

say "Ready"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) echo "Open it with: plak" ;;
  *) echo "Open it with: ~/.local/bin/plak" ;;
esac
command -v claude >/dev/null || echo "The chat needs Claude Code: https://claude.com/claude-code"
