#!/bin/bash
# Installa il modello musicale fuori dal repo, in <modelli di Plak>/neural. Si può rilanciare: riprende da dove era.
# Restano circa 8 GB: ambiente 1 GB, pesi 7 GB. Durante il primo scaricamento ne servono 19 liberi.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dest="${PLAK_MODELS:-${PLAK_HOME:-$HOME/Library/Application Support/Plak}/models}/neural"
repo=https://github.com/ACE-Music/ACE-Step-1.5
commit=2e59c9d00d62c86ddb3d3b779203a20663f001f7

# English, or Italian when Plak is set to Italian (PLAK_LANG, else settings.json).
lang=${PLAK_LANG:-$(sed -n 's/.*"language"[[:space:]]*:[[:space:]]*"\([a-z]*\)".*/\1/p' "${PLAK_HOME:-$HOME/Library/Application Support/Plak}/settings.json" 2>/dev/null || true)}
say() { if [ "$lang" = it ]; then echo "$2"; else echo "$1"; fi; }

[ "$(uname -m)" = arm64 ] || { say "Needs a Mac with Apple silicon" "Serve un Mac con Apple Silicon" >&2; exit 1; }
command -v uv >/dev/null || { say "uv is missing: brew install uv" "Manca uv: brew install uv" >&2; exit 1; }
mkdir -p "$dest"

[ -x "$dest/venv/bin/python" ] || uv venv --python 3.12 "$dest/venv"
uv pip sync --require-hashes --python "$dest/venv/bin/python" "$here/requirements.lock"

# Il codice ufficiale si usa come libreria, a commit bloccato: niente trust_remote_code.
if [ "$(git -C "$dest/src" rev-parse HEAD 2>/dev/null || true)" != "$commit" ]; then
  rm -rf "$dest/src"
  git clone --quiet --filter=blob:none --no-checkout "$repo" "$dest/src"
  git -C "$dest/src" checkout --quiet "$commit"
fi

PYTHONPATH="$dest/src:$here" "$dest/venv/bin/python" "$here/fetch.py" "$dest/ace"
say "Ready: $dest" "Pronto: $dest"
