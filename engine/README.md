# Motore audio

Una sola fonte DSP in Rust, senza dipendenze, compilata due volte da `./build.sh`:
`web/public/engine/plak-engine.wasm` (simd128, nel repo, con l'impronta in `web/src/engine/build.ts`) e
`target/release/libplak_engine.dylib` (la compila da solo `core/engine_native.py` se manca o è vecchia).
Dopo ogni modifica a `src/` va rilanciato `scripts/heavy.sh engine/build.sh`, sennò il browser suona la versione precedente.

## ABI C (`src/lib.rs`)

Id di tracce, effetti e asset: `oe_id(testo)`, 53 bit in un f64. Tempi in frame a 48 kHz, blocchi da 128.

1. **Progetto.** `oe_compile(json, n, sr)` legge il JSON del contratto (più `only: [trackId]` e `applyMaster: false`) e dà parole f64
   (`oe_compiled_ptr/len`, 0 = errore in `oe_error_ptr/len`, poi `oe_compiled_free`). Si fa fuori dal thread audio.
   `oe_apply(e, parole, n)` fa la differenza: ciò che non cambia conserva lo stato, il resto si sfuma.
2. **Dati.** `oe_plan(e, anticipo)` dice quanti pezzi mancano; `oe_requests` dà coppie (asset, indice) dal più urgente.
   Per ognuno: `oe_chunk_ptr` (nullo = non serve più), si scrivono fino a 8192 frame stereo interlacciati, `oe_chunk_ready(…, frame validi)`.
   Meno di 8192 frame = fine dell'asset. `oe_forget` butta i pezzi di un asset. Se i dati mancano il motore sfuma e aspetta.
3. **Trasporto.** `oe_play(NaN|frame)`, `oe_pause`, `oe_seek`, `oe_loop(inizio, fine)`, `oe_tag` (etichetta riportata negli eventi).
   Per il mixdown `oe_start_exact(inizio - oe_preroll, fine)`: niente dissolvenze; si scartano i primi `oe_preroll + oe_latency` frame.
4. **Audio.** `oe_process` + `oe_out` (128 L, 128 R) oppure `oe_render(e, out, blocchi)` interlacciato.
5. **Dal vivo.** `oe_set_param(e, traccia|0, effetto|0, nome, n, valore)`, `oe_state` (72 f64), `oe_meters`, `oe_spectrum` (64 bande).

## Scelte

- L'automazione sostituisce il valore fisso. Il duck ascolta la sorgente prima del fader; una sorgente muta non comanda, una esclusa dal solo sì.
- Una clip con `notes` suona fino alla fine del suo `renderAssetId`; un `fadeOut` esplicito la taglia sulla durata.
- Clip tagliate a metà suono: micro-dissolvenza di 2 ms ai bordi; clip divise e contigue restano continue al bit.
- Il ritardo della saturazione (37 frame) si compensa leggendo prima le clip di quella traccia.

## Prove

`scripts/heavy.sh cargo test --release` (da `engine/`), `pytest tests/test_engine.py` (da `server/`: stem, code, parità nativo/wasm con node),
`cargo run --release --example fxbench` per il costo di ogni effetto.
