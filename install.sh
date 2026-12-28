#!/bin/bash
# Installa Plak su un Mac con Apple Silicon. Si può rilanciare: riprende da dove era.
#   ./install.sh                 app e comando `plak`
#   ./install.sh --instruments   anche la libreria di strumenti campionati (circa 6 GB)
set -euo pipefail
cd "$(dirname "$0")"
here="$PWD"
say() { printf '\n\033[1m%s\033[0m\n' "$1"; }

[ "$(uname -sm)" = "Darwin arm64" ] || { echo "Serve un Mac con Apple Silicon (M1 o successivo)." >&2; exit 1; }
command -v brew >/dev/null || { echo "Serve Homebrew: https://brew.sh" >&2; exit 1; }

say "Programmi di base"
need() { command -v "$1" >/dev/null || missing+=("$2"); }
missing=()
need ffmpeg ffmpeg; need rubberband rubberband; need fluidsynth fluid-synth; need deno deno
need uv uv; need node node; need cargo rust
if [ ${#missing[@]} -gt 0 ]; then brew install "${missing[@]}"; else echo "ci sono già"; fi

say "Server"
(cd server && uv sync --no-dev)

say "Motore audio"
engine/build.sh native

say "Interfaccia"
(cd web && npm ci --no-fund --no-audit && npm run build)

say "Comando plak"
mkdir -p "$HOME/.local/bin"
ln -sfn "$here/scripts/plak" "$HOME/.local/bin/plak"
echo "$HOME/.local/bin/plak"

if [ "${1:-}" = --instruments ]; then
  say "Strumenti (circa 6 GB)"
  (cd server && uv run --no-dev python ../scripts/install-instruments.py)
fi

say "Pronto"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) echo "Si apre con: plak" ;;
  *) echo "Si apre con: ~/.local/bin/plak" ;;
esac
command -v claude >/dev/null || echo "Per la chat serve Claude Code: https://claude.com/claude-code"
