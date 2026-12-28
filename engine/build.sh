#!/bin/bash
# Compila il motore: wasm per il browser (web/public/engine/) e dylib nativa per Python.
# uso: engine/build.sh [wasm|native]   (senza argomenti: entrambi)
set -euo pipefail
cd "$(dirname "$0")"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-2}"
WHAT="${1:-all}"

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
  cargo build --release --lib
  echo "native: $PWD/target/release/libplak_engine.dylib"
fi
