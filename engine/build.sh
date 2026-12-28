#!/bin/bash
# Compila il motore: wasm per il browser (web/public/engine/) e dylib nativa per Python.
# uso: engine/build.sh [wasm|native]   (senza argomenti: entrambi, e aggiorna prebuilt/)
# In prebuilt/ sta la dylib già compilata, per chi installa Plak senza Rust. origin.txt dice da quali sorgenti viene e la sua impronta:
# si usa solo se corrispondono tutte e due, e solo se cargo non c'è.
set -euo pipefail
cd "$(dirname "$0")"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-2}"
WHAT="${1:-all}"
DYLIB=target/release/libplak_engine.dylib
[ -x "$HOME/.cargo/bin/cargo" ] && PATH="$HOME/.cargo/bin:$PATH"

sha() { shasum -a 256 | cut -c1-64; }
sources() { cat Cargo.toml Cargo.lock $(find src -name '*.rs' | LC_ALL=C sort) | sha; }
origin() { sed -n "s/^$1 //p" prebuilt/origin.txt 2>/dev/null; }
tools() { echo "$(rustc --version), $(ld -version_details 2>/dev/null | sed -n 's/.*"version": "\([^"]*\)".*/ld \1/p' | head -1), sdk $(xcrun --show-sdk-version)"; }

if [ "$WHAT" = tools ]; then tools; exit; fi

if [ "$WHAT" = native ] && ! command -v cargo >/dev/null; then
  if [ "$(uname -m)" != arm64 ] || [ "$(origin sources)" != "$(sources)" ]; then
    echo "The audio engine must be built from these sources, and Rust is not installed: brew install rust" >&2
    exit 127
  fi
  if [ "$(origin dylib)" != "$(sha < prebuilt/libplak_engine.dylib)" ]; then
    echo "engine/prebuilt/libplak_engine.dylib is not the file it should be: it will not be used. Restore it with git, or install Rust to build it." >&2
    exit 3
  fi
  mkdir -p "$(dirname "$DYLIB")"
  cp prebuilt/libplak_engine.dylib "$DYLIB.new"
  mv "$DYLIB.new" "$DYLIB"   # mai scrivere dentro una dylib che un processo sta usando
  echo "native: $PWD/$DYLIB (prebuilt)"
  exit
fi

if [ "$WHAT" != native ]; then
  RUSTFLAGS="-C target-feature=+simd128" cargo build --release --lib --target wasm32-unknown-unknown
  OUT=../web/public/engine/plak-engine.wasm
  mkdir -p "$(dirname "$OUT")"
  cp target/wasm32-unknown-unknown/release/plak_engine.wasm "$OUT"
  # l'impronta entra nell'URL: niente wasm vecchio in cache con un worklet nuovo
  HASH=$(shasum -a 256 "$OUT" | cut -c1-12)
  printf '/** Written by engine/build.sh. */\nexport const ENGINE_BUILD = "%s";\n' "$HASH" > ../web/src/engine/build.ts
  echo "wasm: $(stat -f %z "$OUT") bytes, $(gzip -9c "$OUT" | wc -c | tr -d ' ') compressed, $HASH"
fi
if [ "$WHAT" != wasm ]; then
  # Senza un nome fisso il linker ci scrive la cartella di chi compila: un percorso personale, e un file diverso su ogni Mac.
  RUSTFLAGS="-C link-arg=-Wl,-install_name,@rpath/libplak_engine.dylib" cargo build --release --lib
  echo "native: $PWD/$DYLIB"
fi
if [ "$WHAT" = all ]; then
  mkdir -p prebuilt
  cp "$DYLIB" prebuilt/
  printf 'sources %s\ndylib %s\ntools %s\n' "$(sources)" "$(sha < "$DYLIB")" "$(tools)" > prebuilt/origin.txt
fi
