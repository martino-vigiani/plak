# Audio engine

A single DSP source in Rust, with no dependencies, compiled twice by `./build.sh`:
`web/public/engine/plak-engine.wasm` (simd128, in the repo, with its fingerprint in `web/src/engine/build.ts`) and
`target/release/libplak_engine.dylib` (`core/engine_native.py` compiles it by itself if missing or old).
After every change to `src/` run `scripts/heavy.sh engine/build.sh` again, otherwise the browser plays the previous version.

## C ABI (`src/lib.rs`)

Ids of tracks, effects and assets: `oe_id(text)`, 53 bits in an f64. Times in frames at 48 kHz, blocks of 128.

1. **Project.** `oe_compile(json, n, sr)` reads the contract's JSON (plus `only: [trackId]` and `applyMaster: false`) and returns f64 words
   (`oe_compiled_ptr/len`, 0 = error in `oe_error_ptr/len`, then `oe_compiled_free`). Done off the audio thread.
   `oe_apply(e, words, n)` applies the difference: what does not change keeps its state, the rest is faded.
2. **Data.** `oe_plan(e, lookahead)` says how many chunks are missing; `oe_requests` gives (asset, index) pairs, most urgent first.
   For each: `oe_chunk_ptr` (null = no longer needed), write up to 8192 interleaved stereo frames, `oe_chunk_ready(…, valid frames)`.
   Fewer than 8192 frames = end of the asset. `oe_forget` throws away an asset's chunks. If data is missing the engine fades out and waits.
3. **Transport.** `oe_play(NaN|frame)`, `oe_pause`, `oe_seek`, `oe_loop(start, end)`, `oe_tag` (label reported back in events).
   For the mixdown `oe_start_exact(start - oe_preroll, end)`: no fades; drop the first `oe_preroll + oe_latency` frames.
4. **Audio.** `oe_process` + `oe_out` (128 L, 128 R) or `oe_render(e, out, blocks)` interleaved.
5. **Live.** `oe_set_param(e, track|0, effect|0, name, n, value)`, `oe_state` (72 f64), `oe_meters`, `oe_spectrum` (64 bands).

## Choices

- Automation replaces the fixed value. The duck listens to the source before the fader; a muted source does not drive it, one excluded by solo does.
- A clip with `notes` plays to the end of its `renderAssetId`; an explicit `fadeOut` cuts it at the duration.
- Clips cut in the middle of a sound: 2 ms micro-fade at the edges; split, adjacent clips stay bit-continuous.
- The saturation's delay (37 frames) is compensated by reading that track's clips early.

## Tests

`scripts/heavy.sh cargo test --release` (from `engine/`), `pytest tests/test_engine.py` (from `server/`: stems, tails, native/wasm parity with node),
`cargo run --release --example fxbench` for the cost of each effect.
